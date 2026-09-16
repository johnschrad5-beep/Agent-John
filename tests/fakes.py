"""Test doubles for src.broker.BrokerClient."""

from __future__ import annotations

from datetime import datetime, timezone


class FakeBroker:
    def __init__(self, account_number="429478563", price=100.0, quantity=0.0):
        self.account_number = account_number
        self.price = price
        self.quantity = quantity
        self.quote_time = datetime.now(timezone.utc)
        self.submitted_orders = []
        self.calls = []  # every call made, in order -- lets tests assert none were

    def get_account_number(self) -> str:
        self.calls.append("get_account_number")
        return self.account_number

    def get_quote(self, symbol: str):
        self.calls.append("get_quote")
        return self.price, self.quote_time

    def get_position_quantity(self, symbol: str) -> float:
        self.calls.append("get_position_quantity")
        return self.quantity

    def submit_market_order(self, symbol: str, side: str, quantity: float, account_number: str) -> dict:
        self.calls.append("submit_market_order")
        order = {"symbol": symbol, "side": side, "quantity": quantity, "account_number": account_number}
        self.submitted_orders.append(order)
        return {"id": f"fake-{len(self.submitted_orders)}", **order}


class ExplodingBroker(FakeBroker):
    """A broker whose call named by `fail_on` raises.

    Used for the invariant that a broker exception halts rather than retries:
    an exception during submission can mean the order landed anyway.
    """

    def __init__(self, fail_on="submit_market_order", error=None, **kwargs):
        super().__init__(**kwargs)
        self.fail_on = fail_on
        self.error = error or RuntimeError("broker unavailable")

    def _maybe_fail(self, name):
        if self.fail_on == name:
            raise self.error

    def get_account_number(self) -> str:
        result = super().get_account_number()
        self._maybe_fail("get_account_number")
        return result

    def get_quote(self, symbol: str):
        result = super().get_quote(symbol)
        self._maybe_fail("get_quote")
        return result

    def get_position_quantity(self, symbol: str) -> float:
        result = super().get_position_quantity(symbol)
        self._maybe_fail("get_position_quantity")
        return result

    def submit_market_order(self, symbol: str, side: str, quantity: float, account_number: str) -> dict:
        if self.fail_on == "submit_market_order":
            self.calls.append("submit_market_order")
            raise self.error
        return super().submit_market_order(symbol, side, quantity, account_number)
