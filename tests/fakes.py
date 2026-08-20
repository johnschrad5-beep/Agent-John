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

    def get_account_number(self) -> str:
        return self.account_number

    def get_quote(self, symbol: str):
        return self.price, self.quote_time

    def get_position_quantity(self, symbol: str) -> float:
        return self.quantity

    def submit_market_order(self, symbol: str, side: str, quantity: float, account_number: str) -> dict:
        order = {"symbol": symbol, "side": side, "quantity": quantity, "account_number": account_number}
        self.submitted_orders.append(order)
        return {"id": f"fake-{len(self.submitted_orders)}", **order}
