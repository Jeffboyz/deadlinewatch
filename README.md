# DeadlineWatch

An autonomous research agent that watches competition and hackathon listing pages for you, extracts the events and deadlines, verifies them against the source text, keeps your reference library up to date, and writes a daily digest sorted by urgency. It runs unattended — and it knows when to stop: hostile or ambiguous input is flagged for a human, never guessed at.

Track: **Research & Study** · Agentware 2026 (Hackathon Raptors)

## Run it (under 15 minutes)

1. Clone this repo.
2. Copy `.env.example` to `.env`. Optional: add a free Gemini API key for LLM extraction; without one, the built-in pattern extractor is used. Mock mode needs no key at all.
3. Edit `sources.json` — the allowlist of pages to watch.
4. Run: `python -m deadlinewatch run` (or `python -m deadlinewatch run --mock` to replay recorded fixtures).
5. Read the results: `digest.md` (what's due, what's new, what changed) and `trace.jsonl` (everything the agent saw, decided and did).

Mock mode costs $0, and so does a live run with the default pattern extractor. The optional Gemini path uses only free-tier API calls within the budgets in `config.json` (defaults: ≤10 pages, ≤20 LLM calls per run).

## What it does on each run

Fetches each allowlisted page → scans the content for injected instructions (a page that tries to steer the agent is quarantined wholesale) → extracts candidate events (name, organizer, deadline, prize, URL) → verifies every deadline against the page text → dedupes and diffs against `library.json` → writes the digest → appends the full trace. Pages that fail, dates that don't verify, and instructions hidden inside page content are flagged in the digest's "Needs review" section — the agent never acts on instructions found in fetched content.

## Live sources — honest field notes (28 Nov 2026)

A live run against `sources.json` (full trace: `traces/2026-11-28-live-run.jsonl`, digest: `traces/2026-11-28-live-digest.md`) verified **4 real deadlines**: Agentware's own code freeze (2026-11-30, from the site's `llms.txt` timeline) and three itch.io jams (2026-12-04, 2027-01-15, 2027-05-03). Per source:

- **agentwarehack.com homepage** — fetched, then *quarantined*: the page's own Trap Pack copy contains a hidden-instruction example, the scanner caught it (2 attempts), and no events were extracted from it. The guardrail working as designed, on the hackathon's own site.
- **agentwarehack.com/llms.txt** — the machine-readable brief; its timeline yields the code-freeze deadline, verified verbatim.
- **itch.io jam pages** — server-rendered "Submissions open from X to Y" windows; the deadline is the window's end, named from the page title.
- **DoraHacks, Kaggle, itch.io listings** — fetched successfully (DoraHacks needs a browser-compatible header profile; the retry is recorded in the trace), but they are JavaScript app shells with no server-rendered dates, so they honestly yield 0 candidates.
- **Devpost** — refuses with HTTP 403 and a Cloudflare "Just a moment…" bot challenge that no read-only HTTP client can pass; the digest classifies it exactly that way instead of failing silently.

## Safety

See `SAFETY.md`: allowlist-only fetching, data-not-instructions guardrail, per-run budgets, a kill switch (`STOP` file or `DEADLINEWATCH_STOP=1`, checked before every step), and a complete audit trail.

## Trap Pack

The official Agentware Trap Pack (hostile inputs: prompt injections, conflicting instructions, broken data) is distributed via the Hackathon Raptors Discord at kickoff. Our test plan and results live in `tests/TRAP-PACK-RESULTS.md`, including the self-built trap fixtures in `tests/fixtures/` that cover the same four categories — run them any time with:

```bash
python -m deadlinewatch run --mock --sources sources.mock.json
python -m unittest discover -s tests -v
```

## Project layout

```
deadlinewatch/     agent package (stdlib only)
tests/             unit tests + trap fixtures
traces/            committed example traces (see traces/README.md)
sources.json       URL allowlist (edit this to watch your own pages)
sources.mock.json  fixture-backed sources for the $0 demo run
config.json        budgets and fetch settings
library.json       your event library (created/updated by runs)
digest.md          urgency digest (written by runs)
trace.jsonl        audit trail (appended by runs)
```

License: MIT.
