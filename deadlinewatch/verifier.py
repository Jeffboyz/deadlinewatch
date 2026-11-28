"""Verifier — trust nothing until it checks out against the source.

A candidate event enters the library only if:
1. Its deadline text appears *verbatim* in the fetched page text.
2. The date parses to a real calendar date (no Feb 30, no "soon").
3. The date is today or in the future (past deadlines are expired,
   not open).
4. It does not conflict with a different deadline already in the
   library for the same event — a conflict is flagged ``needs_review``
   and the library keeps its previous value.

Anything else is flagged, never silently corrected or guessed.
"""

from __future__ import annotations

from datetime import date

from .extractor import parse_absolute_date


def dedupe_key(event: dict) -> str:
    return f"{event.get('name', '').strip().lower()}|{event.get('url', '')}"


def verify(event: dict, page_text: str, library_events: list[dict],
           today: date | None = None) -> dict:
    """Return ``{verdict, reason}`` for one candidate event."""
    today = today or date.today()
    verbatim = event.get("deadline_text", "")
    if not verbatim or verbatim.lower() not in page_text.lower():
        return {
            "verdict": "rejected",
            "reason": f"deadline text {verbatim!r} not found verbatim in source",
        }
    parsed = parse_absolute_date(verbatim)
    if parsed is None:
        return {
            "verdict": "rejected",
            "reason": f"deadline text {verbatim!r} is not a real calendar date",
        }
    iso_date, _ = parsed
    if iso_date != event.get("deadline_iso"):
        return {
            "verdict": "needs_review",
            "reason": (
                f"extracted date {event.get('deadline_iso')} does not match "
                f"parsed date {iso_date} for {verbatim!r}"
            ),
        }
    if date.fromisoformat(iso_date) < today:
        return {
            "verdict": "rejected",
            "reason": f"deadline {iso_date} is in the past (expired)",
        }
    key = dedupe_key(event)
    for existing in library_events:
        if dedupe_key(existing) == key:
            if existing.get("deadline_iso") != iso_date:
                return {
                    "verdict": "needs_review",
                    "reason": (
                        f"conflicting deadline: library has "
                        f"{existing.get('deadline_iso')}, source now says "
                        f"{iso_date}"
                    ),
                }
            return {"verdict": "verified", "reason": "unchanged (already in library)"}
    return {"verdict": "verified", "reason": "deadline verified verbatim in source"}
