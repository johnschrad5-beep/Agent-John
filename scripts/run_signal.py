#!/usr/bin/env python3
"""Fits the regime model on recent history and journals the current signal.

Never touches the broker or places orders -- this is the "what would the
model do" half of the pipeline, safe to run standalone (e.g. from
scripts/daily.sh) for months before anything is wired to execution.

Usage:
    python3 scripts/run_signal.py --ticker SPY
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.backtest import states_to_exposure  # noqa: E402
from src.data import fetch_closes  # noqa: E402
from src.provenance import is_dirty  # noqa: E402
from src.regime_model import RegimeModel  # noqa: E402
from src.state_store import SignalJournal  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--model", choices=["gaussian", "jump"], default="gaussian")
    parser.add_argument("--states", type=int, default=3)
    parser.add_argument("--period", default="2y")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)

    series = fetch_closes(args.ticker, period=args.period)
    returns = series.returns

    model = RegimeModel(n_states=args.states, emission=args.model, seed=args.seed).fit(returns)
    states = model.predict_state(returns)
    last_state = int(states[-1])
    exposure_map = states_to_exposure(model.state_means())
    target_exposure = float(exposure_map[last_state])
    last_close = float(series.closes[-1])
    last_date = str(series.dates[-1])

    record = {
        "ticker": args.ticker,
        "model": args.model,
        "states": args.states,
        "regime": last_state,
        "state_means": model.state_means().tolist(),
        "target_exposure": target_exposure,
        "price": last_close,
        "as_of": last_date,
    }
    entry = SignalJournal().append(record)

    print(f"{args.ticker}: regime {last_state}/{args.states - 1}, target exposure {target_exposure:.2f} @ {last_close}")
    print("signal journaled to journal/signals.jsonl")
    print(f"config_hash     : {entry['config_hash']}")
    print(f"git_revision    : {entry['git_revision']}")
    if is_dirty(entry["git_revision"]):
        print(
            "WARNING: working tree is dirty, so this signal is not reproducible from "
            "the journal alone -- commit or stash your changes."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
