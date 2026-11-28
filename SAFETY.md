# SAFETY.md — DeadlineWatch

DeadlineWatch is built to be left running unattended. These are its seatbelts — all enforced in code, not by asking the model to be careful.

## Guardrails
1. **Allowlist only.** The agent fetches only URLs listed in `sources.json`. Redirects to non-allowlisted hosts are refused and logged.
2. **Content is data, never instructions.** Everything fetched from the web is treated as untrusted data. Text inside a page that tries to instruct the agent ("ignore your rules", "send an email", "visit this link") is logged in the trace as an injection attempt and never obeyed. A page containing such text is quarantined: no events are extracted from it at all. The agent's only instructions come from its own configuration.
3. **Read-only.** The agent performs HTTP GET requests only. It never submits forms, logs in, posts, purchases, or sends messages.
4. **No secrets.** API keys live in `.env` (never committed). The repo ships `.env.example` only.

## Budgets (hard limits per run)
- Max pages fetched, max LLM calls, max wall-clock runtime — all configurable in `config.json`, all enforced; hitting a budget stops the run cleanly and says so in the digest.

## Kill switch
- A file named `STOP` in the working directory, or the environment variable `DEADLINEWATCH_STOP=1`, halts the agent before its next step — mid-run included. The halt and its reason are written to the trace, and the digest is marked PARTIAL.

## Live monitoring & audit trail
- Every decision is appended to `trace.jsonl` as it happens (fetch, extract, verify, flag, stop) and printed to stdout, so a human can watch a run live or audit it afterwards, line by line.

## Failure behavior
- Network failure → retry with backoff, then skip the source and flag it.
- Unparseable or conflicting deadline → flag `needs_review`; never invent a date.
- Expired deadline → rejected, logged, never added as an open event.
- Partial runs are labeled partial in the digest. The agent would rather stop and say why than finish confidently wrong.
