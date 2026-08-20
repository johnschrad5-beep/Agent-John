"""Command-line entry point: python -m src.cli <command> [options]"""

from __future__ import annotations

import argparse
import sys

from .backtest import run_backtest
from .data import fetch_closes, synthetic_regime_series


def _load_returns(args: argparse.Namespace):
    if args.ticker:
        try:
            series = fetch_closes(args.ticker, period=args.period)
            return series.returns, f"{args.ticker} ({args.period})"
        except Exception as exc:  # network unavailable, bad ticker, etc.
            print(f"warning: could not fetch {args.ticker!r} ({exc}); falling back to synthetic data", file=sys.stderr)
    series, _ = synthetic_regime_series(seed=args.seed)
    return series.returns, "synthetic"


def cmd_backtest(args: argparse.Namespace) -> int:
    returns, source = _load_returns(args)
    result = run_backtest(
        returns,
        n_states=args.states,
        emission=args.model,
        cost_bps=args.cost_bps,
        seed=args.seed,
    )
    m = result.metrics
    print(f"data source        : {source}")
    print(f"model               : {args.model}, {args.states} states")
    print(f"observations        : {len(returns)}")
    print(f"total return        : {m.total_return:+.2%}")
    print(f"CAGR                : {m.cagr:+.2%}")
    print(f"annualized vol      : {m.annualized_vol:.2%}")
    print(f"Sharpe              : {m.sharpe:.2f}")
    print(f"max drawdown        : {m.max_drawdown:.2%}")
    print(f"trades              : {m.n_trades}")
    print(f"win rate (in mkt)   : {m.win_rate:.2%}")
    print(f"state means         : {result.model.state_means()}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="markov-regime-strategy")
    sub = parser.add_subparsers(dest="command", required=True)

    bt = sub.add_parser("backtest", help="fit a regime model and backtest its implied exposure")
    bt.add_argument("--model", choices=["gaussian", "jump"], default="gaussian")
    bt.add_argument("--states", type=int, default=3)
    bt.add_argument("--ticker", default=None, help="fetch history via yfinance; omit for synthetic data")
    bt.add_argument("--period", default="5y", help="yfinance period, e.g. 1y/5y/max")
    bt.add_argument("--cost-bps", type=float, default=5.0, dest="cost_bps")
    bt.add_argument("--seed", type=int, default=0)
    bt.set_defaults(func=cmd_backtest)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
