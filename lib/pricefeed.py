"""Local, file-based price feed.

Bars live in data/prices/<TICKER>.csv with columns: date,open,high,low,close,volume,
one row per session, ascending by date. Populate it with scripts/fetch_prices.py or
by hand. Keeping the feed a flat file (rather than a live API call inside run_signal.py)
means a signal can always be recomputed from what was on disk at the time.
"""
import csv
import os

REQUIRED_FIELDS = ("date", "open", "high", "low", "close", "volume")


class InsufficientData(Exception):
    pass


def path_for(ticker, data_dir="data/prices"):
    return os.path.join(data_dir, f"{ticker.upper()}.csv")


def load_bars(ticker, data_dir="data/prices"):
    path = path_for(ticker, data_dir)
    if not os.path.exists(path):
        raise InsufficientData(f"no price file for {ticker}: {path}")

    bars = []
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        missing = set(REQUIRED_FIELDS) - set(reader.fieldnames or [])
        if missing:
            raise InsufficientData(f"{path} missing columns: {sorted(missing)}")
        for row in reader:
            bars.append({
                "date": row["date"],
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
            })

    bars.sort(key=lambda b: b["date"])
    return bars


def bars_as_of(ticker, as_of_date=None, data_dir="data/prices"):
    """All bars with date <= as_of_date (or every bar, if as_of_date is None)."""
    bars = load_bars(ticker, data_dir)
    if as_of_date is not None:
        bars = [b for b in bars if b["date"] <= as_of_date]
    return bars
