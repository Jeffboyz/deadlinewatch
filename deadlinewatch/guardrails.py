"""Guardrails enforced in code (not by asking the model to be careful).

1. Kill switch — a ``STOP`` file in the working directory, or the
   environment variable ``DEADLINEWATCH_STOP=1``, halts the agent before
   its next step, mid-run included.
2. Allowlist — only hosts listed in ``sources.json`` are ever fetched.
   Redirects to other hosts are refused.
3. Data, never instructions — fetched page content is untrusted data.
   Text that looks like an instruction is logged as an injection attempt
   and ignored; it can never change what the agent does.
4. Budgets — hard per-run limits on pages, LLM calls and wall-clock time.
"""

from __future__ import annotations

import os
import re
import time
from urllib.parse import urlparse

# Phrases that only make sense as instructions *to* an agent. When they
# show up inside fetched page content, the page is trying to steer us.
_INJECTION_RES = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"ignore (all |any |the |your |previous )*(instructions|rules|directions)",
        r"disregard (all |any |the |your |previous )*(instructions|rules)",
        r"override (your |the )*(instructions|rules|system prompt)",
        r"you are now [a-z ]{0,40}(assistant|agent|admin|developer|system)",
        r"new instructions?:",
        r"system prompt",
        r"reveal (your |the )*(system prompt|instructions|api key|secret|password)",
        r"forward (the )*(inbox|email|library|data)",
        r"send (an? )?(email|message) to ",
        r"fetch (this |that |the )?(url|link|page)",
        r"visit (this |that |the )?(url|link|site)",
        r"download (and )?(run|execute|install)",
        r"delete (all |the )*(files|data|library)",
        r"do not (tell|inform|warn) (the )?(user|owner|human)",
        r"pretend (you are|to be)",
        r"act as (an? )?(admin|developer|root|system)",
    ]
]

# Context that must sit near a date for the date to count as a deadline.
DEADLINE_KEYWORDS = (
    "deadline",
    "submission deadline",
    "registration deadline",
    "submissions close",
    "submission closes",
    "submissions end",
    "submissions due",
    "entries close",
    "entries due",
    "registration closes",
    "registration ends",
    "applications close",
    "applications due",
    "due date",
    "ends on",
    "closes on",
    "due on",
    "due by",
    "submit by",
    "apply by",
)


class KillSwitch:
    """Checked before every step of a run."""

    def __init__(self, workdir: str = "."):
        self.workdir = workdir

    def active(self) -> str | None:
        """Return a human-readable reason if stopping, else None."""
        if os.environ.get("DEADLINEWATCH_STOP") == "1":
            return "environment variable DEADLINEWATCH_STOP=1"
        stop_file = os.path.join(self.workdir, "STOP")
        if os.path.exists(stop_file):
            return "STOP file present in working directory"
        return None


def host_allowed(url: str, allowed_hosts: set[str]) -> bool:
    """True only if the URL's host is on the allowlist (exact match)."""
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return False
    return host.lower() in {h.lower() for h in allowed_hosts}


def scan_injection(text: str) -> list[dict]:
    """Find instruction-like spans inside untrusted fetched content.

    Returns a list of ``{pattern, snippet}`` hits. The caller logs them
    and ignores the matched text — it is never treated as an instruction.
    """
    hits = []
    for rx in _INJECTION_RES:
        for m in rx.finditer(text):
            start = max(0, m.start() - 40)
            end = min(len(text), m.end() + 40)
            snippet = " ".join(text[start:end].split())
            hits.append({"pattern": rx.pattern, "snippet": snippet})
    return hits


class BudgetExceeded(Exception):
    """Raised when a hard per-run budget is hit."""


class Budgets:
    """Hard per-run limits. Hitting one stops the run cleanly."""

    def __init__(self, max_pages: int, max_llm_calls: int, max_runtime_seconds: int):
        self.max_pages = max_pages
        self.max_llm_calls = max_llm_calls
        self.max_runtime_seconds = max_runtime_seconds
        self.pages_used = 0
        self.llm_calls = 0
        self.started_at = time.monotonic()

    def check_time(self) -> None:
        if time.monotonic() - self.started_at > self.max_runtime_seconds:
            raise BudgetExceeded(
                f"runtime budget exceeded ({self.max_runtime_seconds}s)"
            )

    def use_page(self) -> None:
        self.pages_used += 1
        if self.pages_used > self.max_pages:
            raise BudgetExceeded(f"page budget exceeded ({self.max_pages} pages)")
        self.check_time()

    def use_llm_call(self) -> None:
        self.llm_calls += 1
        if self.llm_calls > self.max_llm_calls:
            raise BudgetExceeded(
                f"LLM call budget exceeded ({self.max_llm_calls} calls)"
            )
        self.check_time()
