"""scripts/run_execute.py must refuse a halted or unpinned system before it
constructs RobinhoodBroker -- whose __init__ authenticates, which is itself a
broker interaction."""

import importlib.util
import json

import pytest

from src.killswitch import engage_halt
from src.paths import REPO_ROOT


@pytest.fixture
def run_execute():
    path = REPO_ROOT / "scripts" / "run_execute.py"
    spec = importlib.util.spec_from_file_location("run_execute_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def no_broker_allowed(run_execute, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("RobinhoodBroker must not be constructed here")

    monkeypatch.setattr(run_execute, "RobinhoodBroker", boom)


ARGV = ["--ticker", "SPY", "--mode", "live", "--account", "429478563"]


def test_halted_system_exits_without_authenticating(run_execute, no_broker_allowed, monkeypatch, tmp_path, capsys):
    halt_path = tmp_path / "HALT"
    engage_halt("stood down", path=halt_path)
    monkeypatch.setattr(run_execute, "HALT_PATH", halt_path)

    assert run_execute.main(ARGV) == 2
    assert "stood down" in capsys.readouterr().err


def test_unpinned_config_exits_without_authenticating(run_execute, no_broker_allowed, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(run_execute, "HALT_PATH", tmp_path / "absent-HALT")
    bad_pin = tmp_path / "guardrails.json"
    bad_pin.write_text(json.dumps({"expected_config_hash": "0" * 64}) + "\n")
    monkeypatch.setattr(run_execute, "PIN_PATH", bad_pin)

    assert run_execute.main(ARGV) == 1
    assert "mismatch" in capsys.readouterr().err
