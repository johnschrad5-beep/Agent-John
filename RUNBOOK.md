# Runbook

Operating instructions for the scheduled runner. Read `CLAUDE.md` for the invariants
this depends on.

## Architecture

```
run_signal.py  ──writes──>  logs/signals.jsonl  ──reads──>  run_execute.py
     │                                                            │
  model, features                                          guardrails, broker
  (all the judgment)                                       (no judgment at all)
                                                                  │
                                                          logs/orders.jsonl
                                                                  │
                                                            reconcile.py
```

The executor cannot compute a signal. If the log is missing or stale it does nothing.
That is the property that makes the rest of this safe to schedule.

## Modes, in the order you should use them

| Mode | What it does | Run it for |
|---|---|---|
| `alert` | Computes the order, journals it, sends nothing | Months |
| `paper` | Simulated fills against `state/paper_account.json` | Months |
| `live` | Unimplemented stub that raises | Only after the above |

Alert mode produces an order journal directly comparable to a live run. That journal
is your evidence. Run it across at least one regime change — with states averaging
150+ days, three weeks tells you nothing.

## Daily operation

```bash
./scripts/daily.sh SPY alert              # signal + alert
./scripts/daily.sh SPY paper 512.30       # signal + paper fill + reconcile
```

Install the schedule from `scripts/crontab.example`. `daily.sh` takes an flock, so an
overlapping cron fire exits cleanly rather than racing.

## The kill switch

```bash
echo "reason" > state/HALT     # stop everything, takes effect on the next run
rm state/HALT                  # resume
```

A file, not a config flag, so you can engage it from a phone over SSH without a
restart. `reconcile.py` engages it automatically on an integrity fault, as does
`run_execute.py` on a broker exception — because a broker exception may mean the order
landed anyway, and guessing is worse than stopping.

## Guardrails

Edit `guardrails.json`. Two kinds of check:

**Hard failures** block the order entirely: kill switch, stale or future-dated signal,
config-hash mismatch, NaN or out-of-bounds weight, malformed probabilities, price
drift since the signal, equity floor, order rate limit, dust-sized change.

**Size caps** clamp the order instead of rejecting it: daily weight change, per-order
notional, remaining daily turnover budget. A model going from flat to fully invested
ramps over several days rather than being blocked forever.

Once a config is blessed, pin it:

```json
{"expected_config_hash": "f4d49dccb576"}
```

Now any change to model or strategy parameters blocks trading until you consciously
update the pin. This is the check that catches "someone edited config.yaml and forgot".

## Exit codes

| Code | Meaning | Action |
|---|---|---|
| 0 | Traded, or correctly did nothing | None |
| 1 | Error | Read the traceback |
| 2 | Insufficient data | Check the price feed |
| 3 | Blocked by guardrail or halted | Read the failure list |
| 4 | Reconciliation fault, kill switch engaged | Investigate before resuming |

Exit 3 is normal and common. Exit 4 never is.

## When something looks wrong

1. `cat state/HALT` — is it already halted, and why?
2. `tail logs/orders.jsonl` — what was attempted, what was rejected, what filled?
3. `grep <signal_id> logs/signals.jsonl` — the full feature vector that produced it.
4. `python3 scripts/reconcile.py --ticker SPY --price <px> --no-halt` — report without
   halting further.

Every signal record carries its config hash, git revision, and feature vector, so any
decision can be reproduced months later. If the git revision ends in `-dirty`, it
cannot be — that is why the guardrails warn on it.

## Known gaps you must close before live

- **Holiday calendar.** Not handled. A holiday produces a stale signal that the
  freshness guardrail rejects, which is safe but noisy. Check a calendar before the
  signal step instead.
- **The 16:15 timing problem.** A signal from the 16:00 close cannot be executed at
  that price. Either execute at the next open and accept the gap, or compute intraday
  on an incomplete bar. The backtester assumes the former. Do not let the two
  disagree silently — that discrepancy is a slow leak that shows up as unexplained
  underperformance versus the backtest.
- **Corporate actions.** A split turns 100 shares into 400 and makes reconciliation
  fire a false integrity fault. Handle before live.
- **`LiveBroker`.** Read its docstring. Partial fills, rejects, settlement, buying
  power, and reconciliation against broker truth are the work.

## What not to automate

Claude, or any LLM, should not be in the execution path. Reading the repo into a chat
and asking for a position is not running the model — it is asking for an impression of
the model, and two identical chats can disagree. Use Claude Code to write and review
this code, diagnose a regime flip, and analyze the monthly journal. Not to pull the
trigger.
