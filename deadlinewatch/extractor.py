"""Extractor — turns page text into candidate events.

Two paths, same output shape:
1. Pattern extractor (default, no key, no cost): finds absolute dates
   that sit next to a deadline keyword, and takes the event name from
   the nearest preceding heading-like line.
2. Gemini extractor (optional, ``GEMINI_API_KEY`` set): one LLM call per
   page, page content passed as quoted DATA with a strict JSON schema.
   Any failure falls back to the pattern extractor and is traced.

A candidate is only a *candidate*: :mod:`verifier` must still confirm
the deadline appears verbatim in the source text before it enters the
library. Nothing here is ever trusted on its own.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from datetime import date, datetime

from .guardrails import DEADLINE_KEYWORDS

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MONTH_RE = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)"
)

# Absolute dates only — relative phrasing ("in 3 days", "soon") can never
# be verified verbatim, so it is never extracted as a deadline.
_DATE_RES = [
    re.compile(rf"\b{_MONTH_RE}\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.IGNORECASE),
    re.compile(rf"\b(\d{{1,2}})\s+{_MONTH_RE}\s+(\d{{4}})\b", re.IGNORECASE),
    re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"),
]
_PRIZE_RE = re.compile(r"([$€£]\s?[\d,]+(?:\.\d{2})?|\bUSD\s?[\d,]+)")
_ORGANIZER_RE = re.compile(
    r"\b(?:by|hosted by|organized by|organised by)\s+([A-Z][\w&' .-]{1,60})"
)


def html_to_text(html_text: str) -> str:
    """Strip tags/scripts/styles; keep one line per block element."""
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html_text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|h[1-6]|li|tr|section|article)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def extract_title(html_text: str) -> str | None:
    """The page's <title>, cleaned — often the event name on detail pages."""
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html_text)
    if not m:
        return None
    title = html_lib.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))
    title = " ".join(title.split()).strip()
    return title or None


# "Submissions open from <date> to <date>" (itch.io jam pages): the
# deadline is the END of the window, never the start.
_RANGE_RE = re.compile(
    r"submissions open from\s+(.+?)\s+to\s+(.+?)\s*(?:\.|$)", re.IGNORECASE
)


def parse_absolute_date(match_text: str) -> tuple[str, str] | None:
    """Parse one absolute date string -> (iso_date, verbatim) or None."""
    for rx in _DATE_RES:
        m = rx.search(match_text)
        if not m:
            continue
        groups = m.groups()
        try:
            if rx is _DATE_RES[2]:  # ISO YYYY-MM-DD
                year, month, day = (int(g) for g in groups)
            elif rx is _DATE_RES[0]:  # Month D, YYYY
                month = _month_from(m.group(0))
                day, year = int(groups[0]), int(groups[1])
            else:  # D Month YYYY — groups are (day, year)
                day = int(groups[0])
                month = _month_from(m.group(0))
                year = int(groups[1])
            parsed = date(year, month, day)  # raises on e.g. Feb 30
        except (ValueError, KeyError):
            return None
        return parsed.isoformat(), m.group(0)
    return None


def _month_from(text: str) -> int:
    m = re.search(_MONTH_RE, text, re.IGNORECASE)
    if not m:
        raise KeyError("no month")
    return _MONTHS[m.group(0).lower()[:3]]


def _nearest_name(lines: list[str], line_idx: int) -> str:
    """Walk up from the deadline line for a heading-like event name.

    Headings are short lines without a date, without trailing sentence
    punctuation, and not metadata lines ("Hosted by …", "Organized by …").
    """
    for i in range(line_idx, max(-1, line_idx - 4), -1):
        line = lines[i]
        words = line.split()
        if not 2 <= len(words) <= 12:
            continue
        if any(rx.search(line) for rx in _DATE_RES):
            continue
        if line.endswith("."):
            continue
        if re.match(r"(?i)^(hosted|organized|organised|by|update|note)\b", line):
            continue
        name = re.sub(r"^#+\s*", "", line)  # markdown heading marker
        return name.strip(" -–—:|").strip()
    return ""


def _schedule_name(line: str, verbatim: str) -> str:
    """Name for date-first schedule lines (timelines, llms.txt, …).

    Lines shaped like ``- November 30, 2026, 18:00 UTC: Code freeze,
    submissions due`` carry the event's name *after* the date, in the
    description. The description is cut at the first deadline keyword
    so what remains is the name ("Code freeze"). Returns "" when the
    line is not date-first.
    """
    s = line.strip().lstrip("-*•").strip()
    if not s.lower().startswith(verbatim.lower()):
        return ""
    rest = s[len(verbatim):].strip(" ,;")
    if ":" in rest:
        rest = rest.split(":")[-1].strip()
    low = rest.lower()
    cut = len(rest)
    for kw in DEADLINE_KEYWORDS:
        idx = low.find(kw)
        if 0 <= idx < cut:
            cut = idx
    name = rest[:cut].strip(" ,;:—–-")
    words = name.split()
    if 1 <= len(words) <= 10:
        return name
    return ""


def _clean_title(title: str) -> str:
    """Drop a trailing site suffix (" - itch.io", " | Kaggle") from a title."""
    cleaned = re.sub(
        r"\s+[-|–—]\s+(itch\.io|kaggle|devpost|dorahacks)\s*$",
        "", title, flags=re.IGNORECASE,
    ).strip()
    return cleaned or title


def extract_events(text: str, source_url: str,
                   page_title: str | None = None) -> list[dict]:
    """Pattern extraction. Returns candidate events (unverified)."""
    plain = text if "<" not in text else html_to_text(text)
    lines = plain.split("\n")
    candidates: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def _add(name: str, iso_date: str, verbatim: str, window: str) -> None:
        key = (name.lower(), iso_date)
        if key in seen:
            return
        seen.add(key)
        prize_match = _PRIZE_RE.search(window)
        org_match = _ORGANIZER_RE.search(window)
        candidates.append(
            {
                "name": name,
                "organizer": org_match.group(1).strip() if org_match else "",
                "deadline_text": verbatim,
                "deadline_iso": iso_date,
                "prize": prize_match.group(0).strip() if prize_match else "",
                "url": source_url,
                "source": source_url,
            }
        )

    # Submission-window ranges first: "Submissions open from X to Y"
    # means the deadline is Y (the close), never X (the open).
    range_lines: set[int] = set()
    range_isos: set[str] = set()
    for idx, line in enumerate(lines):
        m = _RANGE_RE.search(line)
        if not m:
            continue
        parsed_end = parse_absolute_date(m.group(2))
        if parsed_end is None:
            continue
        iso_date, verbatim = parsed_end
        range_lines.add(idx)
        range_isos.add(iso_date)
        name = _clean_title(page_title) if page_title else ""
        if not name:
            name = _nearest_name(lines, idx)
        if not name:
            name = f"Event on {source_url}"
        _add(name, iso_date, verbatim, line)

    for idx, line in enumerate(lines):
        if idx in range_lines:
            continue
        low = line.lower()
        if not any(kw in low for kw in DEADLINE_KEYWORDS):
            continue
        # Search this line and the next one for a date.
        window = line + " " + (lines[idx + 1] if idx + 1 < len(lines) else "")
        parsed = parse_absolute_date(window)
        if parsed is None:
            continue
        iso_date, verbatim = parsed
        if iso_date in range_isos:
            # The page's official submission window already produced a
            # candidate for this deadline; a body-text restatement of
            # the same date (a host-written schedule section, say) is
            # the same event, not a second one.
            continue
        name = _schedule_name(line, verbatim) or _nearest_name(lines, idx)
        if not name:
            name = f"Event on {source_url}"
        _add(name, iso_date, verbatim, window)
    return candidates


def events_to_jsonable(events: list[dict]) -> str:
    return json.dumps(events, ensure_ascii=False, indent=2)
