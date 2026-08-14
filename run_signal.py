#!/usr/bin/env python3
"""Compute today's signal and journal it. All the judgment lives here and in
lib/features.py + lib/model.py -- run_execute.py never imports either.

Exit codes: 0 = signal computed and journaled, 1 = error, 2 = insufficient data.
"""
import argparse
import sys
import traceback
import uuid
from datetime import datetime, timezone

from lib import config as config_lib
from lib import features, gitinfo, jsonl, model
from lib.pricefeed import InsufficientData, bars_as_of


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--as-of", default=None, help="YYYY-MM-DD, defaults to latest bar")
    parser.add_argument("--config", default=config_lib.DEFAULT_PATH)
    parser.add_argument("--signals-log", default="logs/signals.jsonl")
    parser.add_argument("--data-dir", default="data/prices")
    args = parser.parse_args()

    try:
        cfg = config_lib.load(args.config)
        config_hash = config_lib.content_hash(args.config)
        bars = bars_as_of(args.ticker, args.as_of, args.data_dir)
        feature_vector = features.compute(bars, cfg)
        signal = model.compute_signal(feature_vector, cfg)
    except InsufficientData as e:
        print(f"insufficient data for {args.ticker}: {e}", file=sys.stderr)
        return 2
    except Exception:
        traceback.print_exc()
        return 1

    record = {
        "signal_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "ticker": args.ticker.upper(),
        "as_of_date": feature_vector["as_of_date"],
        "close_price": feature_vector["close"],
        "target_weight": signal["target_weight"],
        "probability": signal["probability"],
        "model_version": signal["model_version"],
        "feature_vector": feature_vector,
        "config_hash": config_hash,
        "git_revision": gitinfo.revision(),
    }
    jsonl.append(args.signals_log, record)

    print(
        f"{record['ticker']} {record['as_of_date']}: "
        f"weight={record['target_weight']:.4f} "
        f"prob={record['probability']:.4f} "
        f"signal_id={record['signal_id']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
