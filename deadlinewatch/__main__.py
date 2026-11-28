"""CLI: python -m deadlinewatch run [--mock] [--sources S] [--config C] [--workdir D]

Runs one full unattended watch cycle. Exit code 0 = clean finish
(including a clean kill-switch stop); 1 = run-ending error.
"""

from __future__ import annotations

import argparse
import sys

from .runner import run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="deadlinewatch",
        description="Autonomous competition-deadline watcher (Agentware 2026).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run_p = sub.add_parser("run", help="run one full watch cycle")
    run_p.add_argument("--mock", action="store_true",
                       help="replay recorded fixtures instead of the network")
    run_p.add_argument("--sources", default="sources.json",
                       help="allowlist file (default: sources.json)")
    run_p.add_argument("--config", default="config.json",
                       help="config file (default: config.json)")
    run_p.add_argument("--workdir", default=".",
                       help="working directory (default: current directory)")
    run_p.add_argument("--quiet", action="store_true",
                       help="do not print live trace lines to stdout")
    args = parser.parse_args(argv)

    if args.command == "run":
        return run(
            workdir=args.workdir,
            sources_path=args.sources,
            config_path=args.config,
            mock=args.mock,
            quiet=args.quiet,
        )
    return 2


if __name__ == "__main__":
    sys.exit(main())
