"""Broker abstraction. RobinhoodBroker wraps robin_stocks; anything conforming
to BrokerClient can stand in for it in tests (see tests/fakes.py)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol


class BrokerClient(Protocol):
    def get_account_number(self) -> str: ...

    def get_quote(self, symbol: str) -> tuple[float, datetime]:
        """Returns (last_trade_price, as_of)."""
        ...

    def get_position_quantity(self, symbol: str) -> float: ...

    def submit_market_order(self, symbol: str, side: str, quantity: float, account_number: str) -> dict:
        """side is 'buy' or 'sell'. Returns the broker's raw order response."""
        ...


class RobinhoodBroker:
    """Assumes a session already exists (see scripts/rh_auth.py) -- login()
    here just picks up the cached, pickled session robin_stocks stores rather
    than prompting interactively."""

    def __init__(self):
        import robin_stocks.robinhood as robinhood

        self._rh = robinhood
        self._rh.authentication.login()

    def get_account_number(self) -> str:
        profile = self._rh.profiles.load_account_profile()
        if not profile or "account_number" not in profile:
            raise RuntimeError("could not load Robinhood account profile; run scripts/rh_auth.py first")
        return profile["account_number"]

    def get_quote(self, symbol: str) -> tuple[float, datetime]:
        quotes = self._rh.stocks.get_quotes(symbol)
        if not quotes or quotes[0] is None:
            raise RuntimeError(f"no quote returned for {symbol!r}")
        price = float(quotes[0]["last_trade_price"])
        return price, datetime.now(timezone.utc)

    def get_position_quantity(self, symbol: str) -> float:
        positions = self._rh.account.get_open_stock_positions()
        for position in positions or []:
            instrument_symbol = self._rh.stocks.get_symbol_by_url(position["instrument"])
            if instrument_symbol == symbol:
                return float(position["quantity"])
        return 0.0

    def submit_market_order(self, symbol: str, side: str, quantity: float, account_number: str) -> dict:
        if side == "buy":
            fn = self._rh.orders.order_buy_market
        elif side == "sell":
            fn = self._rh.orders.order_sell_market
        else:
            raise ValueError(f"side must be 'buy' or 'sell', got {side!r}")
        return fn(symbol, quantity, account_number=account_number)
