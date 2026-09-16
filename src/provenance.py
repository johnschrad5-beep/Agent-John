"""Stamps every journaled record with enough context to reproduce the decision
that produced it, months later, from the record alone.

Two fields, attached by the journal writers in src/state_store.py so no caller
can forget them:

  * ``config_hash``  - src.config.content_hash() of the effective risk config.
  * ``git_revision`` - HEAD, suffixed ``-dirty`` when the working tree has
    uncommitted changes. A ``-dirty`` revision means the recorded code is not
    recoverable from git for that record; it is a signal to fix, not silence.
"""

from __future__ import annotations

import subprocess
from functools import lru_cache

from .config import content_hash
from .paths import REPO_ROOT

UNKNOWN_REVISION = "unknown"


def _git(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip()


@lru_cache(maxsize=1)
def git_revision() -> str:
    """HEAD, plus a ``-dirty`` suffix when the tree has uncommitted changes.

    Cached: the revision cannot meaningfully change inside one run, and this
    is called on every journal append.
    """
    head = _git("rev-parse", "HEAD")
    if head is None:
        return UNKNOWN_REVISION
    porcelain = _git("status", "--porcelain")
    if porcelain is None:
        return f"{head}-dirty-unknown"
    return f"{head}-dirty" if porcelain else head


def is_dirty(revision: str | None = None) -> bool:
    return "-dirty" in (revision if revision is not None else git_revision())


def provenance() -> dict:
    """The self-describing fields every signal and order record carries."""
    return {"config_hash": content_hash(), "git_revision": git_revision()}
