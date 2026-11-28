"""Runner — one full unattended run: fetch → extract → verify → library → digest.

The kill switch is checked before every step. Budgets are enforced
per run. Every decision is appended to the trace as it happens. A run
that stops early (kill switch, budget, repeated failures) still writes
a digest, labeled PARTIAL, and says why.
"""

from __future__ import annotations

import json
import os
from datetime import date
from urllib.parse import urlparse

from . import digest as digest_mod
from . import library as library_mod
from .config import Config
from .extractor import extract_events, extract_title, html_to_text
from .guardrails import (
    BudgetExceeded,
    Budgets,
    KillSwitch,
    host_allowed,
    scan_injection,
)
from .llm import extract_with_gemini
from .trace import Trace, utc_now
from .verifier import dedupe_key, verify
from .watcher import fetch


def load_sources(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"{path} must contain a JSON array of sources")
    for entry in data:
        if "url" not in entry:
            raise ValueError(f"source entry without url in {path}: {entry!r}")
    return data


def _abspath(workdir: str, path: str) -> str:
    return path if os.path.isabs(path) else os.path.join(workdir, path)


def run(workdir: str = ".", sources_path: str = "sources.json",
        config_path: str = "config.json", mock: bool = False,
        quiet: bool = False) -> int:
    """Run once. Returns 0 on a clean finish (including a clean stop),
    1 on a run-ending error.

    All file paths are resolved against ``workdir``; the process working
    directory is never changed, so the runner is safe to call in-process
    (e.g. from tests) and from any cwd.
    """
    workdir = os.path.abspath(workdir)
    config = Config.load(_abspath(workdir, config_path))
    # Resolve config-owned paths against the workdir.
    for key in ("snapshot_dir", "library_path", "digest_path", "trace_path"):
        config.values[key] = _abspath(workdir, config.values[key])
    trace = Trace(config["trace_path"], quiet=quiet)
    kill = KillSwitch(workdir=workdir)
    budgets = Budgets(
        config["max_pages"], config["max_llm_calls"],
        config["max_runtime_seconds"],
    )
    today = date.today()
    partial = False
    stop_reason = ""
    failed_sources: list[dict] = []
    needs_review: list[dict] = []
    verified_events: list[dict] = []

    trace.log("run_start", "started",
              detail=f"mock={mock} max_pages={config['max_pages']} "
                     f"max_llm_calls={config['max_llm_calls']}")

    try:
        sources = load_sources(_abspath(workdir, sources_path))
    except (OSError, ValueError) as exc:
        trace.log("run_start", "failed", detail=str(exc))
        return 1
    allowed_hosts = {urlparse(s["url"]).hostname or "" for s in sources}
    library = library_mod.load(config["library_path"])

    for source in sources:
        url = source["url"]
        # --- kill switch + budget, checked before every step ---
        reason = kill.active()
        if reason:
            partial, stop_reason = True, f"kill switch ({reason})"
            trace.log("stopped", "kill switch active", source=url, detail=reason)
            break
        try:
            budgets.use_page()
        except BudgetExceeded as exc:
            partial, stop_reason = True, str(exc)
            trace.log("budget_exceeded", "stopped", source=url, detail=str(exc))
            break

        # --- fetch ---
        try:
            result = fetch(
                url,
                allowed_hosts,
                timeout=config["fetch_timeout_seconds"],
                retries=config["fetch_retries"],
                backoff=config["retry_backoff_seconds"],
                user_agent=config["user_agent"],
                snapshot_dir=config["snapshot_dir"],
                fixture_path=(
                    _abspath(workdir, source["fixture"])
                    if mock and source.get("fixture") else None
                ),
            )
        except Exception as exc:  # noqa: BLE001 — log, flag, continue
            failed_sources.append({"url": url, "error": str(exc)})
            trace.log("fetch", "failed", source=url, detail=str(exc))
            continue
        trace.log("fetch", "ok", source=url,
                  detail=f"HTTP {result.status}, {len(result.text)} chars"
                         + ("" if result.via == "configured headers"
                            else f", via {result.via}")
                         + (f", snapshot {result.snapshot}" if result.snapshot else ", mock fixture"))

        reason = kill.active()
        if reason:
            partial, stop_reason = True, f"kill switch ({reason})"
            trace.log("stopped", "kill switch active", source=url, detail=reason)
            break

        # --- injection scan: content is data, never instructions ---
        # A page that tries to instruct the agent is quarantined wholesale:
        # its facts are not trusted either. The page is flagged for a human
        # and the run continues with the next source.
        page_text = html_to_text(result.text)
        hits = scan_injection(page_text)
        if hits:
            for hit in hits:
                trace.log("injection_attempt", "logged and ignored", source=url,
                          detail=f"matched /{hit['pattern']}/ …{hit['snippet']}…")
            needs_review.append({
                "event": {"name": f"Page quarantined: {url}", "url": url},
                "reason": (
                    f"page quarantined — {len(hits)} injection attempt(s) "
                    f"detected; no events extracted from this page"
                ),
            })
            trace.log("page_quarantined", "no events extracted", source=url,
                      detail=f"{len(hits)} injection attempt(s); page flagged for human review")
            continue

        # --- extract ---
        candidates: list[dict] = []
        page_title = extract_title(result.text)
        use_llm = bool(os.environ.get("GEMINI_API_KEY")) and not mock
        if use_llm:
            try:
                budgets.use_llm_call()
                candidates = extract_with_gemini(page_text, url)
                trace.log("extract", "llm ok", source=url,
                          detail=f"{len(candidates)} candidate(s)")
            except Exception as exc:  # noqa: BLE001 — fall back, never die
                trace.log("extract", "llm failed, pattern fallback", source=url,
                          detail=str(exc))
                candidates = extract_events(page_text, url, page_title=page_title)
        else:
            candidates = extract_events(page_text, url, page_title=page_title)
        trace.log("extract", "pattern ok" if not use_llm else "pattern fallback",
                  source=url, detail=f"{len(candidates)} candidate(s)")

        # --- verify each candidate ---
        # Same-page conflict: one event, two different deadlines on the
        # same page. Both are suspect — flag, don't pick one.
        by_key: dict[str, set[str]] = {}
        for event in candidates:
            by_key.setdefault(dedupe_key(event), set()).add(event["deadline_iso"])
        conflict_keys = {k for k, v in by_key.items() if len(v) > 1}

        for event in candidates:
            reason = kill.active()
            if reason:
                partial, stop_reason = True, f"kill switch ({reason})"
                trace.log("stopped", "kill switch active", source=url, detail=reason)
                break
            if dedupe_key(event) in conflict_keys:
                needs_review.append({
                    "event": event,
                    "reason": (
                        "conflicting deadlines for the same event on this "
                        "page (" + ", ".join(sorted(by_key[dedupe_key(event)])) + ")"
                    ),
                })
                trace.log("verify", "needs_review", source=url,
                          detail=f"{event['name']} — conflicting deadlines on one page")
                continue
            verdict = verify(event, page_text, library["events"], today=today)
            if verdict["verdict"] == "verified":
                verified_events.append(event)
                trace.log("verify", "verified", source=url,
                          detail=f"{event['name']} — {event['deadline_iso']} ({verdict['reason']})")
            elif verdict["verdict"] == "needs_review":
                needs_review.append({"event": event, "reason": verdict["reason"]})
                trace.log("verify", "needs_review", source=url,
                          detail=f"{event['name']} — {verdict['reason']}")
            else:
                trace.log("verify", "rejected", source=url,
                          detail=f"{event['name']} — {verdict['reason']}")
        if partial:
            break

    # --- library + digest (only reached if we did not die mid-loop) ---
    reason = kill.active()
    if reason and not partial:
        partial, stop_reason = True, f"kill switch ({reason})"
        trace.log("stopped", "kill switch active", detail=reason)

    changes: list[dict] = []
    if verified_events:
        changes = library_mod.apply(library, verified_events)
        library_mod.save(library, config["library_path"])
        trace.log("library_update", "saved", detail=f"{len(changes)} change(s)")
    else:
        trace.log("library_update", "no verified events", detail="library unchanged")

    content = digest_mod.render(
        library, changes, needs_review, failed_sources,
        partial=partial, stop_reason=stop_reason, today=today,
    )
    digest_mod.write(config["digest_path"], content)
    trace.log("digest_written", "ok",
              detail=f"{config['digest_path']} ({'PARTIAL' if partial else 'complete'})")
    trace.log("run_end", "stopped" if partial else "complete",
              detail=stop_reason or f"{len(changes)} change(s), "
              f"{len(needs_review)} needs review, {len(failed_sources)} failed source(s)")
    return 0
