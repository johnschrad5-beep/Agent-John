"""Local, file-backed persistence for the execution loop.

Two files, both under a caller-supplied directory (defaults to state/ and
journal/ at the repo root):

  * ``account_state.json`` - per-symbol position/stop-out/order history and
    the current day's traded notional. Rewritten atomically on every update.
  * ``signals.jsonl``       - append-only log of every generated signal,
    one JSON object per line.
  * ``orders.jsonl``        - append-only log of every order decision and every
    submission attempt, one JSON object per line.

Both journals are append-only: lines are never edited, reordered, or deleted,
including to correct a bad record -- append a correction instead. Reconcile,
rate limits and turnover budgets all read these files as a truthful, ordered
record of what actually happened. Both stamp every record with `config_hash`
and `git_revision` (see src/provenance.py) in the writer, so no caller can
journal a record that isn't self-describing.

This is intentionally simple (no DB) since the whole system is meant to be
run standalone by cron, one process at a time.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from order_constraints import AccountState, PositionState

from .provenance import provenance

DEFAULT_STATE_PATH = Path("state/account_state.json")
DEFAULT_JOURNAL_PATH = Path("journal/signals.jsonl")
DEFAULT_ORDER_JOURNAL_PATH = Path("journal/orders.jsonl")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _parse(dt_str: str) -> datetime:
    return datetime.fromisoformat(dt_str)


class StateStore:
    def __init__(self, path: Path = DEFAULT_STATE_PATH):
        self.path = Path(path)
        self._data = self._load_raw()

    def _load_raw(self) -> dict:
        if not self.path.exists():
            return {
                "positions": {},  # symbol -> {quantity, opened_at}
                "last_stop_out_at": {},  # symbol -> iso timestamp
                "recent_order_times": [],  # list of iso timestamps
                "daily": {"date": None, "notional_traded": 0.0},
            }
        with open(self.path) as f:
            return json.load(f)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(".tmp")
        with open(tmp_path, "w") as f:
            json.dump(self._data, f, indent=2, sort_keys=True)
        os.replace(tmp_path, self.path)

    def _rollover_daily_if_needed(self, now: datetime) -> None:
        today = now.date().isoformat()
        if self._data["daily"]["date"] != today:
            self._data["daily"] = {"date": today, "notional_traded": 0.0}

    def record_order_filled(
        self,
        symbol: str,
        notional: float,
        is_new_position: bool,
        price: float | None = None,
        now: datetime | None = None,
    ) -> None:
        now = now or _now()
        self._rollover_daily_if_needed(now)
        self._data["daily"]["notional_traded"] += notional
        self._data["recent_order_times"].append(_iso(now))
        # keep the recent-order log bounded
        self._data["recent_order_times"] = self._data["recent_order_times"][-500:]
        if is_new_position:
            self._data["positions"][symbol] = {"opened_at": _iso(now), "entry_price": price}
        self._save()

    def get_position_meta(self, symbol: str) -> dict | None:
        return self._data["positions"].get(symbol)

    def record_stop_out(self, symbol: str, now: datetime | None = None) -> None:
        now = now or _now()
        self._data["last_stop_out_at"][symbol] = _iso(now)
        self._data["positions"].pop(symbol, None)
        self._save()

    def record_position_closed(self, symbol: str) -> None:
        self._data["positions"].pop(symbol, None)
        self._save()

    def get_account_state(self, symbol: str, quantity: float, risk_limits: dict, now: datetime | None = None) -> AccountState:
        """Builds an order_constraints.AccountState for `symbol` from persisted
        history plus live `quantity` from the broker (the source of truth for
        current size), applying daily-budget rollover as of `now`."""
        now = now or _now()
        self._rollover_daily_if_needed(now)

        pos_raw = self._data["positions"].get(symbol)
        position = None
        if quantity:
            opened_at = _parse(pos_raw["opened_at"]) if pos_raw and pos_raw.get("opened_at") else now
            position = PositionState(symbol=symbol, quantity=quantity, opened_at=opened_at)

        last_stop_out_at = {
            sym: _parse(ts) for sym, ts in self._data["last_stop_out_at"].items()
        }
        recent_order_times = tuple(_parse(ts) for ts in self._data["recent_order_times"])

        return AccountState(
            position=position,
            last_stop_out_at=last_stop_out_at,
            recent_order_times=recent_order_times,
            daily_notional_traded=self._data["daily"]["notional_traded"],
            daily_notional_limit=risk_limits["daily_notional_limit"],
            max_order_notional=risk_limits["max_order_notional"],
            turnover_budget_remaining=risk_limits["turnover_budget_remaining"],
        )


class _AppendOnlyJournal:
    """One JSON object per line, appended and never rewritten."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def append(self, record: dict, now: datetime | None = None) -> dict:
        """Appends `record`, stamped with a timestamp and its provenance.

        Provenance is applied last so a record can never claim a config_hash or
        git_revision other than the one actually in force at write time.
        """
        now = now or _now()
        entry = {"timestamp": _iso(now), **record, **provenance()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
        return entry

    def read_all(self) -> list[dict]:
        if not self.path.exists():
            return []
        with open(self.path) as f:
            return [json.loads(line) for line in f if line.strip()]

    def latest(self) -> dict | None:
        entries = self.read_all()
        return entries[-1] if entries else None


class SignalJournal(_AppendOnlyJournal):
    def __init__(self, path: Path = DEFAULT_JOURNAL_PATH):
        super().__init__(path)


class OrderJournal(_AppendOnlyJournal):
    """Every order decision, and the outcome of every submission attempt.

    Two record shapes, distinguished by ``event``:

      * ``decision``   - what the pipeline ruled on a candidate order, written
        whether or not anything was submitted.
      * ``submission`` - the outcome of a live submit: ``filed`` when the
        broker accepted it, or ``unknown`` when the call raised, in which case
        the order may or may not have landed and the system is halted.
    """

    def __init__(self, path: Path = DEFAULT_ORDER_JOURNAL_PATH):
        super().__init__(path)

    def record_decision(self, ticker, decision, side, mode, now=None) -> dict:
        return self.append(
            {
                "event": "decision",
                "ticker": ticker,
                "mode": mode,
                "side": side,
                "action": decision.order.action.value,
                "verdict": decision.verdict.value,
                "rule": decision.rule,
                "reason": decision.reason,
                "quantity": decision.order.quantity,
                "price": decision.order.price,
                "notional": decision.order.notional,
            },
            now=now,
        )

    def record_submission(self, ticker, decision, side, outcome, response=None, error=None, now=None) -> dict:
        return self.append(
            {
                "event": "submission",
                "ticker": ticker,
                "side": side,
                "action": decision.order.action.value,
                "outcome": outcome,
                "quantity": decision.order.quantity,
                "price": decision.order.price,
                "notional": decision.order.notional,
                "broker_response": response,
                "error": error,
            },
            now=now,
        )
