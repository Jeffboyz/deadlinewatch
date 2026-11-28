"""Append-only audit trace.

Every decision the agent makes is one JSON object per line in
``trace.jsonl``: ``{ts, run_id, step, source, decision, detail}``.
The same lines are printed to stdout as they happen so a human can watch
a run live (the "live monitoring" safety-bonus item).
"""

from __future__ import annotations

import json
import time
import uuid


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Trace:
    def __init__(self, path: str, run_id: str | None = None, quiet: bool = False):
        self.path = path
        self.run_id = run_id or uuid.uuid4().hex[:8]
        self.quiet = quiet

    def log(self, step: str, decision: str, source: str = "", detail: str = "") -> dict:
        record = {
            "ts": utc_now(),
            "run_id": self.run_id,
            "step": step,
            "source": source,
            "decision": decision,
            "detail": detail,
        }
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        if not self.quiet:
            line = f"[{record['ts']}] {step}: {decision}"
            if source:
                line += f" | {source}"
            if detail:
                line += f" — {detail}"
            print(line, flush=True)
        return record
