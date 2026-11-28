# traces/

Committed example traces — real runs of DeadlineWatch, so judges can read
what the agent did without running it first.

- `2026-11-28-mock-run.jsonl` — full mock run over `sources.mock.json`
  (clean page, injection trap, conflict trap, broken-data trap).
  23 trace lines: 2 events verified and added, 1 page quarantined,
  2 conflicting deadlines flagged, 1 expired date rejected.
- `2026-11-28-mock-digest.md` — the digest that run wrote.

Live runs append to the working directory's `trace.jsonl`; copy a
representative one here before submitting if you want judges to see a
live-network trace too.
