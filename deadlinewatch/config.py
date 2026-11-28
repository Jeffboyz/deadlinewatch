"""Configuration for DeadlineWatch.

Values come from ``config.json`` in the working directory; a few may be
overridden by environment variables (documented in ``.env.example``).
No secrets are read from this file — API keys live only in ``.env``.
"""

from __future__ import annotations

import json
import os

DEFAULTS = {
    "max_pages": 10,               # max pages fetched per run
    "max_llm_calls": 20,           # max LLM extraction calls per run
    "max_runtime_seconds": 600,    # max wall-clock seconds per run
    "fetch_timeout_seconds": 20,   # per-attempt HTTP timeout
    "fetch_retries": 2,            # retries after the first attempt
    "retry_backoff_seconds": 2,    # base backoff between retries
    "user_agent": (
        "DeadlineWatch/0.1 (Agentware 2026 research agent; "
        "read-only; https://github.com/Jeffboyz/deadlinewatch)"
    ),
    "snapshot_dir": "snapshots",
    "library_path": "library.json",
    "digest_path": "digest.md",
    "trace_path": "trace.jsonl",
}


class Config:
    """A loaded, validated run configuration."""

    def __init__(self, values: dict | None = None):
        merged = dict(DEFAULTS)
        if values:
            unknown = sorted(set(values) - set(DEFAULTS))
            if unknown:
                raise ValueError(f"unknown config keys: {', '.join(unknown)}")
            merged.update(values)
        # Environment overrides (budgets only — never secrets here).
        if os.environ.get("DEADLINEWATCH_MAX_PAGES"):
            merged["max_pages"] = int(os.environ["DEADLINEWATCH_MAX_PAGES"])
        if os.environ.get("DEADLINEWATCH_MAX_RUNTIME_SECONDS"):
            merged["max_runtime_seconds"] = int(
                os.environ["DEADLINEWATCH_MAX_RUNTIME_SECONDS"]
            )
        self.values = merged

    @classmethod
    def load(cls, path: str = "config.json") -> "Config":
        try:
            with open(path, encoding="utf-8") as f:
                values = json.load(f)
        except FileNotFoundError:
            values = {}
        if not isinstance(values, dict):
            raise ValueError(f"{path} must contain a JSON object")
        return cls(values)

    def __getitem__(self, key: str):
        return self.values[key]

    def get(self, key: str, default=None):
        return self.values.get(key, default)
