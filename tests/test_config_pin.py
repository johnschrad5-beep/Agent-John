import json

import pytest

from src.config import (
    ConfigPinError,
    config_payload,
    content_hash,
    read_pin,
    verify_config_pin,
)


def write_pin(path, value):
    path.write_text(json.dumps({"expected_config_hash": value}) + "\n")
    return path


def test_hash_is_stable_across_calls():
    assert content_hash() == content_hash()


def test_hash_covers_constraints_and_risk_limits():
    payload = config_payload()
    assert "constraints" in payload and "risk_limits" in payload
    assert payload["risk_limits"]["stop_loss_pct"] == pytest.approx(0.08)


def test_changing_any_env_var_moves_the_hash(monkeypatch):
    before = content_hash()
    monkeypatch.setenv("MRS_STOP_LOSS_PCT", "0.5")
    assert content_hash() != before


def test_changing_a_constraint_moves_the_hash(monkeypatch):
    before = content_hash()
    monkeypatch.setenv("MRS_MIN_HOLD_HOURS", "99")
    assert content_hash() != before


def test_verify_passes_on_matching_pin(tmp_path):
    path = write_pin(tmp_path / "guardrails.json", content_hash())
    assert verify_config_pin(path) == content_hash()


def test_verify_blocks_when_pin_missing(tmp_path):
    with pytest.raises(ConfigPinError, match="no usable expected_config_hash"):
        verify_config_pin(tmp_path / "absent.json")


def test_verify_blocks_on_mismatch(tmp_path):
    path = write_pin(tmp_path / "guardrails.json", "0" * 64)
    with pytest.raises(ConfigPinError, match="mismatch"):
        verify_config_pin(path)


def test_verify_blocks_after_an_unpinned_config_change(tmp_path, monkeypatch):
    """The point of the pin: a config change is inert until re-pinned."""
    path = write_pin(tmp_path / "guardrails.json", content_hash())
    monkeypatch.setenv("MRS_MAX_ORDER_NOTIONAL", "1000000")
    with pytest.raises(ConfigPinError, match="mismatch"):
        verify_config_pin(path)


def test_malformed_pin_file_is_no_pin(tmp_path):
    path = tmp_path / "guardrails.json"
    path.write_text("not json at all")
    assert read_pin(path) is None


def test_repo_pin_matches_default_config():
    """guardrails.json as committed must pin the default configuration."""
    from src.paths import PIN_PATH

    assert read_pin(PIN_PATH) == content_hash()
