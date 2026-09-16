"""Repo-root-anchored locations for the files the execution loop depends on.

Anchored rather than relative so a cron job's working directory can't silently
point the kill switch or the config pin at a different (or missing) file.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

#: Kill switch. Presence blocks every order -- see src/killswitch.py.
HALT_PATH = REPO_ROOT / "state" / "HALT"

#: Pinned config hash. Must match src.config.content_hash() or orders block.
PIN_PATH = REPO_ROOT / "guardrails.json"
