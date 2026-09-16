#!/usr/bin/env python3
"""Show or update the config pin in guardrails.json.

The pin is what makes a config change inert until someone consciously accepts
it: run_execute.py blocks every order while the pin disagrees with the config
that is actually loaded. Updating it is a separate, deliberate step, which is
why it lives in its own script and why nothing in the signal or execute path
may call it.

Usage:
    python3 scripts/pin_config.py            # show current vs pinned
    python3 scripts/pin_config.py --write    # accept the current config
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import config_payload, content_hash, read_pin  # noqa: E402
from src.paths import PIN_PATH  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="pin the current configuration")
    parser.add_argument("--show-config", action="store_true", help="print the configuration being hashed")
    args = parser.parse_args(argv)

    current = content_hash()
    pinned = read_pin(PIN_PATH)

    if args.show_config:
        print(json.dumps(config_payload(), indent=2, sort_keys=True))

    print(f"current config hash : {current}")
    print(f"pinned in {PIN_PATH.name}   : {pinned or '(none)'}")

    if not args.write:
        if pinned == current:
            print("pin matches: orders are allowed through.")
            return 0
        print("PIN MISMATCH: every order is blocked. Review the config change, then re-run with --write.")
        return 1

    PIN_PATH.write_text(
        json.dumps(
            {
                "expected_config_hash": current,
                "pinned_at": datetime.now(timezone.utc).isoformat(),
                "note": (
                    "Pins the effective risk configuration (see src/config.py:config_payload). "
                    "Orders are blocked while this disagrees with the loaded config. "
                    "Update deliberately, with scripts/pin_config.py --write, never automatically."
                ),
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    print(f"pinned {current} in {PIN_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
