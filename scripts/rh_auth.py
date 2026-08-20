#!/usr/bin/env python3
"""Logs the runner into Robinhood and caches its own session token, isolated
from any other robin_stocks session on this machine via --pickle-name.

Credentials are never hardcoded or logged: read from ROBINHOOD_USERNAME /
ROBINHOOD_PASSWORD env vars, falling back to an interactive prompt
(getpass hides the password). MFA is prompted for interactively if
Robinhood challenges the login -- this requires a real terminal and,
for device-approval challenges, approving the login from the Robinhood
app, hence "desktop required": this cannot be run unattended the first
time or after the cached token expires.

Usage:
    python3 scripts/rh_auth.py                  # interactive login
    python3 scripts/rh_auth.py --status          # check cached session validity
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PICKLE_DIR = Path.home() / ".tokens"


def _pickle_path(pickle_name: str) -> Path:
    return PICKLE_DIR / f"robinhood{pickle_name}.pickle"


def cmd_login(pickle_name: str) -> int:
    import robin_stocks.robinhood as r

    username = os.environ.get("ROBINHOOD_USERNAME") or input("Robinhood username: ")
    password = os.environ.get("ROBINHOOD_PASSWORD") or getpass.getpass("Robinhood password: ")

    try:
        result = r.authentication.login(
            username=username,
            password=password,
            store_session=True,
            pickle_name=pickle_name,
        )
    except Exception as exc:
        print(f"login failed: {exc}", file=sys.stderr)
        return 1

    if not result or "access_token" not in result:
        print("login did not return an access token; check credentials/MFA and try again", file=sys.stderr)
        return 1

    path = _pickle_path(pickle_name)
    print(f"login succeeded, session cached at {path}")
    return 0


def cmd_status(pickle_name: str) -> int:
    import robin_stocks.robinhood as r

    path = _pickle_path(pickle_name)
    if not path.exists():
        print(f"no cached session at {path}; run 'python3 scripts/rh_auth.py' first")
        return 1

    mtime = datetime.fromtimestamp(path.stat().st_mtime)
    print(f"cached session found: {path} (written {mtime.isoformat()})")

    try:
        profile = r.authentication.login(store_session=True, pickle_name=pickle_name)
    except Exception as exc:
        print(f"session appears invalid or expired: {exc}")
        return 1

    if not profile or "access_token" not in profile:
        print("session appears invalid or expired; re-run 'python3 scripts/rh_auth.py'")
        return 1

    print("session is valid")
    print(f"detail: {profile.get('detail')}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--status", action="store_true", help="check cached session instead of logging in")
    parser.add_argument(
        "--pickle-name",
        default="_agent_john",
        help="suffix isolating this runner's cached token from other robin_stocks sessions",
    )
    args = parser.parse_args(argv)

    if args.status:
        return cmd_status(args.pickle_name)
    return cmd_login(args.pickle_name)


if __name__ == "__main__":
    raise SystemExit(main())
