"""End-to-end smoke test: real subprocess calls to run_signal.py, run_execute.py,
and scripts/reconcile.py against a scratch directory, to prove the exit codes and
journal files documented in RUNBOOK.md actually behave that way.
"""
import csv
import hashlib
import json
import os
import subprocess
import sys
from datetime import date, timedelta

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _config_hash(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:12]


def _write_price_csv(path, n_days, start_price=100.0, daily_gain=1.5):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    start = date(2024, 1, 1)
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["date", "open", "high", "low", "close", "volume"])
        price = start_price
        for i in range(n_days):
            d = start + timedelta(days=i)
            writer.writerow([d.isoformat(), price, price, price, price, 1000])
            price += daily_gain


def _setup(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "model:\n"
        "  fast_window: 3\n"
        "  slow_window: 6\n"
        "  vol_lookback: 5\n"
        "  z_scale: 1.0\n"
        "  max_weight: 1.0\n"
        "  long_only: true\n"
        "paper:\n"
        "  starting_equity: 100000.0\n"
    )
    guardrails_path = tmp_path / "guardrails.json"
    guardrails_path.write_text(json.dumps({
        "expected_config_hash": _config_hash(str(config_path)),
        "hard_failures": {
            "max_signal_age_hours": 999999,
            "max_future_skew_minutes": 5,
            "max_abs_weight": 1.0,
            "max_price_drift_pct": 0.5,
            "min_equity": 1000.0,
            "max_orders_per_day": 5,
            "min_weight_change": 0.001,
            "min_order_notional": 1.0,
        },
        "size_caps": {
            "max_daily_weight_change": 1.0,
            "max_order_notional": 1000000.0,
            "daily_turnover_budget": 1000000.0,
        },
    }))
    _write_price_csv(str(tmp_path / "data" / "prices" / "TEST.csv"), n_days=10)
    return config_path, guardrails_path


def _run(script, tmp_path, extra_args):
    return subprocess.run(
        [sys.executable, os.path.join(REPO_ROOT, script)] + extra_args,
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
    )


def test_alert_mode_end_to_end(tmp_path):
    _setup(tmp_path)

    signal_result = _run("run_signal.py", tmp_path, ["--ticker", "TEST"])
    assert signal_result.returncode == 0, signal_result.stderr

    signals_log = tmp_path / "logs" / "signals.jsonl"
    assert signals_log.exists()
    signal_record = json.loads(signals_log.read_text().strip().splitlines()[-1])
    assert signal_record["ticker"] == "TEST"
    assert signal_record["target_weight"] > 0

    execute_result = _run("run_execute.py", tmp_path, ["--ticker", "TEST", "--mode", "alert"])
    assert execute_result.returncode == 0, execute_result.stderr

    orders_log = tmp_path / "logs" / "orders.jsonl"
    order_record = json.loads(orders_log.read_text().strip().splitlines()[-1])
    assert order_record["status"] == "journaled"
    assert not (tmp_path / "state" / "paper_account.json").exists()


def test_missing_signal_blocks_execution(tmp_path):
    _setup(tmp_path)
    result = _run("run_execute.py", tmp_path, ["--ticker", "TEST", "--mode", "alert"])
    assert result.returncode == 2


def test_halt_file_blocks_execution(tmp_path):
    _setup(tmp_path)
    _run("run_signal.py", tmp_path, ["--ticker", "TEST"])

    state_dir = tmp_path / "state"
    state_dir.mkdir()
    (state_dir / "HALT").write_text("manual halt for test\n")

    result = _run("run_execute.py", tmp_path, ["--ticker", "TEST", "--mode", "alert"])
    assert result.returncode == 3
    order_record = json.loads((tmp_path / "logs" / "orders.jsonl").read_text().strip().splitlines()[-1])
    assert order_record["failures"] == ["kill_switch_engaged"]


def test_paper_mode_fills_and_reconciles(tmp_path):
    _setup(tmp_path)
    _run("run_signal.py", tmp_path, ["--ticker", "TEST"])

    execute_result = _run(
        "run_execute.py", tmp_path, ["--ticker", "TEST", "--mode", "paper", "--price", "115.0"]
    )
    assert execute_result.returncode == 0, execute_result.stderr

    account = json.loads((tmp_path / "state" / "paper_account.json").read_text())
    assert account["shares"] > 0
    assert len(account["history"]) == 1

    reconcile_result = _run(
        "scripts/reconcile.py", tmp_path, ["--ticker", "TEST", "--price", "115.0"]
    )
    assert reconcile_result.returncode == 0, reconcile_result.stderr
    assert not (tmp_path / "state" / "HALT").exists()


def test_config_edit_without_pin_update_blocks_trading(tmp_path):
    config_path, _ = _setup(tmp_path)
    _run("run_signal.py", tmp_path, ["--ticker", "TEST"])

    # Simulate "someone edited config.yaml and forgot" to update the pin.
    config_path.write_text(config_path.read_text() + "# edited\n")

    result = _run("run_execute.py", tmp_path, ["--ticker", "TEST", "--mode", "alert"])
    assert result.returncode == 3
    order_record = json.loads((tmp_path / "logs" / "orders.jsonl").read_text().strip().splitlines()[-1])
    assert any("config_hash_mismatch" in f for f in order_record["failures"])
