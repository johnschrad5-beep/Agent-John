# Runbook

Operating instructions for the markov-regime strategy. `INVARIANTS.md` explains
*why* the system is shaped this way; this is *what to do*.

The system is two halves that meet at a journal file:

```
scripts/run_signal.py ──> journal/signals.jsonl ──> scripts/run_execute.py ──> broker
   (all the judgment)         (the handoff)          (arithmetic bounds only)
```

`run_signal.py` never touches the broker. `run_execute.py` never runs a model.
That split is load-bearing — see `INVARIANTS.md`.

## Before every live session

Three checks, in this order. Each one blocks the next.

```bash
python3 scripts/halt.py status          # must say "not halted"
python3 scripts/pin_config.py           # must say "pin matches"
git status --porcelain                  # should be empty
pytest -q                               # must be green
```

A dirty tree does not block orders, but every record written while it is dirty
is stamped `-dirty` and is no longer reproducible from git. Commit or stash
first.

## Daily operation

```bash
# Alert mode: journals what it would do, sends nothing. Run this for months.
./scripts/daily.sh SPY alert

# Once you trust it: generate the signal, then gate it without submitting.
python3 scripts/run_signal.py --ticker SPY
python3 scripts/run_execute.py --ticker SPY --mode dry-run --account <account>

# Live. Requires typing 'y'. There is no unattended live path.
python3 scripts/run_execute.py --ticker SPY --mode live --account <account>
```

Run these from the repository root. `daily.sh` cds there itself, but
`run_signal.py` and `run_execute.py` resolve `journal/` and `state/` relative to
the working directory, so a cron entry that starts elsewhere writes a second,
separate journal. (`state/HALT` and `guardrails.json` are anchored to the repo
and are found from anywhere.) A cron line should look like:

```cron
30 15 * * 1-5 cd /path/to/Agent-John && ./scripts/daily.sh SPY alert
```

`run_execute.py` exit codes:

| Code | Meaning | What to do |
|------|---------|------------|
| 0 | Order approved (and submitted, if live) | Nothing |
| 1 | Blocked: rejected by a rule, unpinned config, wrong account, no signal | Read the message; it names the rule |
| 2 | Halted | See "Clearing a halt" |
| 3 | A broker call raised; the system is now halted | See "After a broker exception" — **check the account first** |

## The kill switch

`state/HALT` stops everything. While it exists, `run_execute.py` will not even
authenticate against the broker.

```bash
python3 scripts/halt.py engage --reason "flash crash, standing down"
python3 scripts/halt.py status
python3 scripts/halt.py clear
```

`touch state/HALT` works too, and so does writing a note into the file by hand
— anything that isn't "absent" halts. Engaging a halt that is already engaged
keeps the original reason, because the first cause is the one worth having.

**A halt also blocks a stop-loss.** This is deliberate (`INVARIANTS.md`, "The
kill switch is checked first") and it has a real cost: a halted system will not
close a losing position. Do not leave a halt engaged and walk away. If you need
the system stopped for a long stretch, close your positions rather than relying
on a halt to manage them.

### Clearing a halt

1. Read the reason: `python3 scripts/halt.py status`.
2. Read the tail of `journal/orders.jsonl`. A halt written by the system is
   always preceded by the record that caused it.
3. Fix the underlying cause. A halt is not a snooze button.
4. `python3 scripts/halt.py clear`.

### After a broker exception (exit code 3)

An exception during submission does not tell you whether the order landed. The
journal records `outcome: "unknown"` and the account state was deliberately not
updated, so the state file does **not** claim a fill.

1. **Check the broker directly** — the app, or `scripts/rh_probe.py`. Establish
   what the account actually holds.
2. Compare against the last `submission` record in `journal/orders.jsonl`.
3. If the order landed and state does not know it, append a correction to the
   journal. **Never edit or delete an existing line** — see `INVARIANTS.md`,
   "Logs are append-only".
4. Only then clear the halt.

## Changing a risk limit

Every limit is an `MRS_*` environment variable (see `src/config.py`). The
effective configuration is hashed and pinned; a change is inert until you accept
it.

```bash
export MRS_MAX_ORDER_NOTIONAL=1000

python3 scripts/pin_config.py               # reports MISMATCH; orders are blocked
python3 scripts/pin_config.py --show-config # inspect exactly what is hashed
python3 scripts/pin_config.py --write       # accept it, deliberately
```

Commit `guardrails.json` together with whatever changed the configuration. If
you set the variable in a shell, a cron job that lacks it resolves a *different*
configuration and will block on the pin — which is the pin doing its job. Put
`MRS_*` overrides where the scheduled run will see them.

## Reading the journals

Both files are append-only JSONL, one object per line, each stamped with
`config_hash` and `git_revision`.

```bash
# What the model has been asking for
tail -5 journal/signals.jsonl | python3 -m json.tool --json-lines

# Every decision and submission attempt
tail -20 journal/orders.jsonl | python3 -m json.tool --json-lines

# Anything that did not cleanly file
grep -F '"outcome": "unknown"' journal/orders.jsonl

# Records written from an unreproducible tree
grep -F -- '-dirty' journal/orders.jsonl
```

`orders.jsonl` holds two record shapes, keyed by `event`:

- `decision` — what the pipeline ruled on a candidate order, written whether or
  not anything was submitted. Carries `verdict`, `rule`, `reason`, `mode`.
- `submission` — the outcome of a live submit: `filed`, `cancelled` (operator
  said no), `halted` (halted while the prompt waited), or `unknown` (the call
  raised; reconcile before trusting anything).

To reproduce an old decision: take `git_revision` from the record, check that
revision out, and confirm `config_hash` matches `scripts/pin_config.py` there.
If the revision ends in `-dirty`, you cannot — that is what the warning was for.

## What not to automate

- **Never put a model call in the execution path.** Claude may write, review and
  test this code, and is useful for reading a journal or diagnosing a regime
  change after the fact. It must never be called at runtime to produce a weight,
  a probability, or a trade decision. `INVARIANTS.md` explains why, and a test
  enforces it.
- **Never run `--mode live` unattended.** The confirmation prompt is the last
  thing standing between a model bug and your account. Do not script around it,
  and do not pipe `yes` into it.
- **Never auto-update the config pin.** If a scheduled job can re-pin, the pin
  protects nothing.
- **Never auto-clear a halt.** Every halt means a human has not yet looked.
- **Never let an agent complete the Robinhood login or click confirm.**
  `scripts/rh_auth.py`, `rh_probe.py` and live runs are for you, on your
  machine, with your credentials.
- **Never edit the journals.** Append a correction instead.

## Files

| Path | Committed | Purpose |
|------|-----------|---------|
| `guardrails.json` | yes | The pinned config hash |
| `state/HALT` | no | Kill switch; presence halts everything |
| `state/account_state.json` | no | Positions, stop-outs, recent orders, daily notional |
| `journal/signals.jsonl` | no | Append-only log of every signal |
| `journal/orders.jsonl` | no | Append-only log of every decision and submission |
