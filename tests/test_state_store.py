from datetime import datetime, timedelta, timezone

from src.config import load_risk_limits
from src.state_store import SignalJournal, StateStore

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_new_position_records_entry_price(tmp_path):
    store = StateStore(tmp_path / "state.json")
    store.record_order_filled("AAPL", notional=1000.0, is_new_position=True, price=100.0, now=NOW)
    meta = store.get_position_meta("AAPL")
    assert meta["entry_price"] == 100.0


def test_account_state_reflects_persisted_history(tmp_path):
    store = StateStore(tmp_path / "state.json")
    store.record_order_filled("AAPL", notional=1000.0, is_new_position=True, price=100.0, now=NOW)
    account = store.get_account_state("AAPL", quantity=10, risk_limits=load_risk_limits(), now=NOW)
    assert account.position.symbol == "AAPL"
    assert account.position.quantity == 10
    assert account.daily_notional_traded == 1000.0


def test_daily_notional_rolls_over_next_day(tmp_path):
    store = StateStore(tmp_path / "state.json")
    store.record_order_filled("AAPL", notional=1000.0, is_new_position=True, price=100.0, now=NOW)
    next_day = NOW + timedelta(days=1)
    account = store.get_account_state("AAPL", quantity=10, risk_limits=load_risk_limits(), now=next_day)
    assert account.daily_notional_traded == 0.0


def test_stop_out_recorded_and_clears_position(tmp_path):
    store = StateStore(tmp_path / "state.json")
    store.record_order_filled("AAPL", notional=1000.0, is_new_position=True, price=100.0, now=NOW)
    store.record_stop_out("AAPL", now=NOW)
    assert store.get_position_meta("AAPL") is None
    account = store.get_account_state("AAPL", quantity=0, risk_limits=load_risk_limits(), now=NOW)
    assert "AAPL" in account.last_stop_out_at


def test_state_persists_across_instances(tmp_path):
    path = tmp_path / "state.json"
    StateStore(path).record_order_filled("AAPL", notional=500.0, is_new_position=True, price=50.0, now=NOW)
    reloaded = StateStore(path)
    assert reloaded.get_position_meta("AAPL")["entry_price"] == 50.0


def test_signal_journal_round_trip(tmp_path):
    journal = SignalJournal(tmp_path / "signals.jsonl")
    journal.append({"ticker": "AAPL", "target_exposure": 0.5}, now=NOW)
    journal.append({"ticker": "MSFT", "target_exposure": 1.0}, now=NOW)
    assert journal.latest()["ticker"] == "MSFT"
    assert len(journal.read_all()) == 2


def test_signal_journal_empty_returns_none(tmp_path):
    journal = SignalJournal(tmp_path / "signals.jsonl")
    assert journal.latest() is None
    assert journal.read_all() == []
