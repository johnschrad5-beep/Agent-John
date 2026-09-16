"""Keeps the whole suite off the repo's real runtime files.

Three of them would otherwise be touched by any test that calls
src.execution.execute: the kill switch (state/HALT), the config pin
(guardrails.json) and the append-only journals under journal/. The journals are
the reason this is autouse rather than opt-in -- they must never be edited or
truncated, so a test that appends to the real one leaves a mess that cannot be
cleaned up without breaking the append-only invariant.
"""

from __future__ import annotations

import json

import pytest

from src import execution
from src.config import content_hash


@pytest.fixture(autouse=True)
def isolate_runtime_files(tmp_path, monkeypatch):
    """Points HALT and the pin at tmp, and chdirs so journal/ + state/ are tmp too."""
    halt_path = tmp_path / "HALT"
    pin_path = tmp_path / "guardrails.json"
    # A pin matching the config as loaded right now, so tests that don't care
    # about pinning are unaffected, while a test that changes an MRS_* env var
    # still sees the mismatch block orders.
    pin_path.write_text(json.dumps({"expected_config_hash": content_hash()}) + "\n")

    monkeypatch.setattr(execution, "HALT_PATH", halt_path)
    monkeypatch.setattr(execution, "PIN_PATH", pin_path)
    monkeypatch.chdir(tmp_path)
    return tmp_path
