#!/usr/bin/env python3
"""Inspect, engage, or clear the kill switch (state/HALT).

While a halt is in force, scripts/run_execute.py refuses to make any broker
call at all. Clearing it is always a deliberate human act -- nothing in the
signal or execute path clears it automatically.

Usage:
    python3 scripts/halt.py status
    python3 scripts/halt.py engage --reason "flash crash, standing down"
    python3 scripts/halt.py clear
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.killswitch import clear_halt, engage_halt, read_halt  # noqa: E402
from src.paths import HALT_PATH  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="report whether a halt is in force")
    engage = sub.add_parser("engage", help="halt the system")
    engage.add_argument("--reason", required=True, help="why -- recorded in the halt file")
    sub.add_parser("clear", help="clear the halt")
    args = parser.parse_args(argv)

    if args.command == "status":
        halt = read_halt(HALT_PATH)
        if halt is None:
            print(f"not halted ({HALT_PATH} absent)")
            return 0
        print(f"HALTED: {halt.describe()}")
        return 1

    if args.command == "engage":
        halt = engage_halt(args.reason, path=HALT_PATH)
        if halt.reason != args.reason:
            print(f"already halted, keeping the original reason: {halt.describe()}")
        else:
            print(f"halted: {halt.describe()}")
        print(f"wrote {HALT_PATH}")
        return 0

    if clear_halt(HALT_PATH):
        print(f"halt cleared ({HALT_PATH} removed)")
    else:
        print("no halt was in force; nothing to clear")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
