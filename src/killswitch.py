"""The kill switch: ``state/HALT``.

If the file exists, the system is halted. It is the first thing checked, both
in src.execution.execute (before any broker call is made) and as rule 0 of
order_constraints.evaluate_order. Nothing downstream can override it -- not
even a stop-loss, which overrides every other rule in the pipeline. That is
deliberate: HALT means "a human needs to look at this before anything else
moves", and a stop-loss that fires on stale or wrong state is exactly the kind
of thing a halt is meant to catch.

The file is written by engage_halt() (on any broker exception) or by hand
(``scripts/halt.py engage --reason ...``, or just ``touch state/HALT``). It is
only ever cleared deliberately, by a human.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .paths import HALT_PATH

NO_REASON = "state/HALT is present but records no reason"


@dataclass(frozen=True)
class Halt:
    reason: str
    engaged_at: str | None = None

    def describe(self) -> str:
        if self.engaged_at:
            return f"{self.reason} (engaged at {self.engaged_at})"
        return self.reason


def read_halt(path: Path = HALT_PATH) -> Halt | None:
    """Returns the active Halt, or None when the system is not halted.

    Tolerates a hand-made file: an empty file, or one holding plain text
    rather than JSON, still halts. Anything that is not "the file is absent"
    halts -- including an unreadable file, since failing open here would
    defeat the entire point of the switch.
    """
    path = Path(path)
    try:
        if not path.exists():
            return None
        raw = path.read_text().strip()
    except OSError as exc:
        return Halt(reason=f"state/HALT could not be read ({exc}); refusing to assume it is clear")

    if not raw:
        return Halt(reason=NO_REASON)

    try:
        data = json.loads(raw)
    except ValueError:
        return Halt(reason=raw.splitlines()[0][:500])

    if not isinstance(data, dict):
        return Halt(reason=str(data)[:500])
    return Halt(
        reason=str(data.get("reason") or NO_REASON)[:500],
        engaged_at=data.get("engaged_at"),
    )


def engage_halt(reason: str, path: Path = HALT_PATH, now: datetime | None = None) -> Halt:
    """Halts the system, and returns the Halt now in force.

    If a halt is already engaged its original reason is kept: the first cause
    is the one worth keeping, and a later symptom overwriting it would lose
    the reason a human is being called in for.
    """
    path = Path(path)
    existing = read_halt(path)
    if existing is not None:
        return existing

    now = now or datetime.now(timezone.utc)
    halt = Halt(reason=reason, engaged_at=now.isoformat())
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    with open(tmp_path, "w") as f:
        json.dump({"reason": halt.reason, "engaged_at": halt.engaged_at}, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp_path, path)
    return halt


def clear_halt(path: Path = HALT_PATH) -> bool:
    """Clears the kill switch. Returns True if a halt was actually in force."""
    path = Path(path)
    if not path.exists():
        return False
    path.unlink()
    return True
