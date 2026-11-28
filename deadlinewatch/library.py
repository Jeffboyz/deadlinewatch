"""Library — the persistent ``library.json`` store.

Dedupe key is (event name, source URL). Applying verified events
produces a change list (``new`` / ``changed`` / ``unchanged``) and a
changelog entry per change, so a human can see exactly what moved and
when. ``needs_review`` events never overwrite library values.
"""

from __future__ import annotations

import json
import os

from .trace import utc_now
from .verifier import dedupe_key


def empty_library() -> dict:
    return {"events": [], "changelog": []}


def load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return empty_library()
    if not isinstance(data, dict) or "events" not in data:
        raise ValueError(f"{path} is not a DeadlineWatch library file")
    data.setdefault("changelog", [])
    return data


def save(library: dict, path: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(library, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def apply(library: dict, verified_events: list[dict]) -> list[dict]:
    """Merge verified events. Returns the list of changes made."""
    changes = []
    by_key = {dedupe_key(e): e for e in library["events"]}
    for event in verified_events:
        key = dedupe_key(event)
        record = {
            "name": event["name"],
            "organizer": event.get("organizer", ""),
            "deadline_text": event["deadline_text"],
            "deadline_iso": event["deadline_iso"],
            "prize": event.get("prize", ""),
            "url": event["url"],
            "source": event.get("source", event["url"]),
            "last_verified": utc_now(),
        }
        existing = by_key.get(key)
        if existing is None:
            library["events"].append(record)
            by_key[key] = record
            changes.append({"kind": "new", "event": record})
            library["changelog"].append(
                {"ts": utc_now(), "kind": "new", "name": record["name"],
                 "deadline_iso": record["deadline_iso"]}
            )
        elif existing.get("deadline_iso") != record["deadline_iso"]:
            old = existing["deadline_iso"]
            existing.update(record)
            changes.append(
                {"kind": "changed", "event": record, "old_deadline_iso": old}
            )
            library["changelog"].append(
                {"ts": utc_now(), "kind": "changed", "name": record["name"],
                 "old_deadline_iso": old, "deadline_iso": record["deadline_iso"]}
            )
        else:
            existing["last_verified"] = record["last_verified"]
            changes.append({"kind": "unchanged", "event": record})
    library["events"].sort(key=lambda e: e.get("deadline_iso", "9999"))
    return changes
