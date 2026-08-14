"""Execution backends. alert mode never touches these; paper and live share the
same call shape so a strategy can move from one to the other without surprises.
"""
import json
import os
from datetime import datetime, timezone


class PaperBroker:
    """Simulated fills against a local ledger file. No slippage, no partial fills --
    it exists to prove the guardrail and journaling plumbing, not to model a market.
    """

    def __init__(self, path, ticker, starting_equity):
        self.path = path
        self.ticker = ticker
        self.starting_equity = starting_equity
        self.account = self._load_or_create()

    def _load_or_create(self):
        if os.path.exists(self.path):
            with open(self.path) as f:
                return json.load(f)
        now = datetime.now(timezone.utc).isoformat()
        account = {
            "ticker": self.ticker,
            "cash": self.starting_equity,
            "shares": 0.0,
            "starting_equity": self.starting_equity,
            "created_at": now,
            "updated_at": now,
            "history": [],
        }
        self._save(account)
        return account

    def _save(self, account):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(account, f, indent=2, sort_keys=True)
        os.replace(tmp, self.path)

    def equity(self, price):
        return self.account["cash"] + self.account["shares"] * price

    def current_weight(self, price):
        equity = self.equity(price)
        if equity <= 0:
            return 0.0
        return (self.account["shares"] * price) / equity

    def fill(self, order_id, price, weight_change):
        equity_before = self.equity(price)
        shares_delta = (weight_change * equity_before) / price

        self.account["cash"] -= shares_delta * price
        self.account["shares"] += shares_delta
        self.account["updated_at"] = datetime.now(timezone.utc).isoformat()
        self.account["history"].append({
            "order_id": order_id,
            "timestamp": self.account["updated_at"],
            "price": price,
            "shares_delta": shares_delta,
            "shares_after": self.account["shares"],
            "cash_after": self.account["cash"],
            "equity_after": self.equity(price),
        })
        self._save(self.account)
        return shares_delta


class LiveBroker:
    """Not implemented. Do not fill this in casually -- see RUNBOOK.md 'Known gaps'.

    Before this can submit a real order it needs, at minimum:
      - Partial fills: an order can fill across multiple prices/times; the journal
        schema here assumes one order -> one fill, which is false for real brokers.
      - Rejects: broker-side rejects (buying power, halted symbol, PDT rules) are a
        distinct outcome from a guardrail rejection and need their own handling.
      - Settlement: cash from a sale is not immediately available; equity and
        buying-power checks must account for T+1/T+2 settlement.
      - Buying power vs. cash: margin accounts make "equity floor" and notional
        caps more subtle than cash + shares * price.
      - Reconciliation against broker truth: state/paper_account.json is authoritative
        for paper mode because this process writes it. For live mode the broker's
        position/cash report is authoritative, and reconcile.py must diff against
        that, not against this process's own guess of what should have happened.
      - On any broker exception, run_execute.py must engage the kill switch --
        an exception here may mean the order landed anyway, and guessing is worse
        than stopping. Do not swallow exceptions to "retry" in this class.
    """

    def submit_order(self, *args, **kwargs):
        raise NotImplementedError("LiveBroker is a stub -- see class docstring")
