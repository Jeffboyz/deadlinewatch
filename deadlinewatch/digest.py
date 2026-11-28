"""Digest — the human-readable ``digest.md`` output.

Open events sorted by days left, then new/changed flags, then the
``needs_review`` section, then failed sources. A partial run (kill
switch, budget, or repeated fetch failures) is labeled PARTIAL at the
top — the agent would rather say so than look complete.
"""

from __future__ import annotations

from datetime import date

from .trace import utc_now


def _days_left(iso_date: str, today: date) -> int | None:
    try:
        return (date.fromisoformat(iso_date) - today).days
    except ValueError:
        return None


def render(library: dict, changes: list[dict], needs_review: list[dict],
           failed_sources: list[dict], partial: bool, stop_reason: str = "",
           today: date | None = None) -> str:
    today = today or date.today()
    now = utc_now()
    lines = [
        "# DeadlineWatch — urgency digest",
        "",
        f"Generated: {now} (UTC). Run status: "
        f"{'**PARTIAL**' + (f' — stopped: {stop_reason}' if stop_reason else '') if partial else 'complete'}.",
        "",
    ]
    events = sorted(
        library.get("events", []),
        key=lambda e: _days_left(e.get("deadline_iso", "9999"), today)
        if _days_left(e.get("deadline_iso", "9999"), today) is not None else 9999,
    )
    if events:
        lines.append("## Due soon")
        lines.append("")
        for e in events:
            days = _days_left(e.get("deadline_iso", ""), today)
            when = f"in {days} day{'s' if days != 1 else ''}" if days is not None else "date unknown"
            if days is not None and days == 0:
                when = "TODAY"
            elif days is not None and days < 0:
                when = f"{-days} day(s) OVERDUE"
            prize = f" — prize {e['prize']}" if e.get("prize") else ""
            org = f" ({e['organizer']})" if e.get("organizer") else ""
            lines.append(
                f"- **{e['name']}**{org} — deadline {e.get('deadline_iso')} "
                f"({when}){prize} — {e.get('url', '')}"
            )
        lines.append("")
    else:
        lines.append("No open events in the library yet.")
        lines.append("")

    new = [c for c in changes if c["kind"] == "new"]
    changed = [c for c in changes if c["kind"] == "changed"]
    if new:
        lines.append("## New this run")
        lines.append("")
        for c in new:
            lines.append(f"- {c['event']['name']} — {c['event']['deadline_iso']}")
        lines.append("")
    if changed:
        lines.append("## Changed deadlines")
        lines.append("")
        for c in changed:
            lines.append(
                f"- {c['event']['name']}: {c.get('old_deadline_iso')} → "
                f"{c['event']['deadline_iso']}"
            )
        lines.append("")

    if needs_review:
        lines.append("## Needs review (not added to the library)")
        lines.append("")
        seen_review: set[tuple[str, str, str]] = set()
        for item in needs_review:
            ev = item["event"]
            key = (ev.get("name", "?"), ev.get("url", ""), item["reason"])
            if key in seen_review:
                continue
            seen_review.add(key)
            lines.append(
                f"- **{ev.get('name', '?')}** ({ev.get('url', '')}): "
                f"{item['reason']}"
            )
        lines.append("")

    if failed_sources:
        lines.append("## Failed sources")
        lines.append("")
        for f in failed_sources:
            lines.append(f"- {f['url']}: {f['error']}")
        lines.append("")

    lines.append("---")
    lines.append(
        "DeadlineWatch never invents a date: a deadline enters the library "
        "only after it is found verbatim in its source page. See "
        "`trace.jsonl` for the full audit trail of this run."
    )
    lines.append("")
    return "\n".join(lines)


def write(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
