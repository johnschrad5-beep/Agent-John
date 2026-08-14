# Invariants

This file documents the properties `RUNBOOK.md` depends on. If you're changing
`run_signal.py`, `run_execute.py`, `lib/guardrails.py`, or `lib/broker.py`, read this
first — the split between them is deliberate, not incidental.

## The signal/execution split is load-bearing

`run_execute.py` and everything it imports (`lib/guardrails.py`, `lib/broker.py`) must
never import `lib/features.py` or `lib/model.py`, and must never compute a weight,
probability, or price target. All judgment lives upstream in `run_signal.py`. The
executor only reads a journaled signal and checks arithmetic bounds on it. This is
what makes it safe to run unattended on a schedule: the part that can be wrong (the
model) is not the part that is allowed to act.

## Logs are append-only

`logs/signals.jsonl` and `logs/orders.jsonl` are written with `lib/jsonl.append` only.
Never edit, reorder, or delete a line that's already there, including to "fix" a bad
record — append a correction instead. Anything that reads history (reconcile, rate
limits, turnover budgets) assumes the file is a truthful, ordered record of what
actually happened.

## Every record is self-describing

Every signal and order carries `config_hash` and `git_revision`. A decision made
today must be reproducible months later from the record alone, without needing to
know what config.yaml or the codebase looked like at the time. If `git_revision` ends
in `-dirty`, that reproducibility guarantee is broken for that record — it's a signal
to fix, not silence.

## The kill switch is checked first

`state/HALT` is the first guardrail evaluated in `lib/guardrails.evaluate`, before any
other check runs. If it's set, no other guardrail result matters and no broker call
happens. Don't reorder this.

## Config changes are inert until pinned

`guardrails.json`'s `expected_config_hash` must match `lib/config.content_hash()` of
the current `config.yaml` or every order is blocked. When you intentionally change
`config.yaml`, updating the pin is a separate, conscious step — never make `run_signal.py`
or `run_execute.py` auto-update it.

## Broker exceptions halt, they don't retry

`run_execute.py` engages `state/HALT` on any exception from a broker call (paper or
live) rather than retrying or swallowing it. An exception during order submission can
mean the order landed anyway; guessing which is worse than stopping and having a human
look.

## No LLM in the execution path

Claude may write, review, and test this code, and may be asked to analyze a journal
or diagnose a regime change after the fact. Claude must never be called at runtime to
produce a weight, a probability, or a trade decision — see `RUNBOOK.md`, "What not to
automate". If you're adding a feature that routes a live decision through a model
call, that's the line; stop and reconsider.
