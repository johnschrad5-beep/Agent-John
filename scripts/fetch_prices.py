#!/usr/bin/env python3
"""Best-effort price feed refresh: pulls daily OHLCV from Stooq (no API key) and
writes data/prices/<TICKER>.csv in the format lib/pricefeed.py expects.

This talks to the network, which the rest of the pipeline deliberately does not --
run_signal.py only ever reads the CSV this script produces. If your environment
has no outbound network access, populate the CSV by hand or from your broker's
export instead; nothing downstream cares how the file got there.
"""
import argparse
import csv
import io
import sys
import urllib.request

STOOQ_URL = "https://stooq.com/q/d/l/?s={symbol}&i=d"


def fetch(ticker):
    symbol = f"{ticker.lower()}.us"
    url = STOOQ_URL.format(symbol=symbol)
    with urllib.request.urlopen(url, timeout=15) as resp:
        text = resp.read().decode()
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    if not rows or "Close" not in (reader.fieldnames or []):
        raise RuntimeError(f"unexpected response for {ticker}: {text[:200]!r}")
    return [
        {
            "date": r["Date"],
            "open": r["Open"],
            "high": r["High"],
            "low": r["Low"],
            "close": r["Close"],
            "volume": r["Volume"],
        }
        for r in rows
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--data-dir", default="data/prices")
    parser.add_argument("--print-last-close", action="store_true")
    args = parser.parse_args()

    try:
        bars = fetch(args.ticker)
    except Exception as e:
        print(f"fetch_prices: could not fetch {args.ticker}: {e}", file=sys.stderr)
        return 1

    from lib.pricefeed import path_for  # local import: only needed on success path
    import os
    os.makedirs(args.data_dir, exist_ok=True)
    path = path_for(args.ticker, args.data_dir)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["date", "open", "high", "low", "close", "volume"])
        writer.writeheader()
        writer.writerows(bars)

    print(f"wrote {len(bars)} bars to {path}")
    if args.print_last_close:
        print(bars[-1]["close"])
    return 0


if __name__ == "__main__":
    sys.path.insert(0, __file__.rsplit("/", 2)[0])
    sys.exit(main())
