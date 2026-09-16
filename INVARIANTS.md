# Invariants

This file documents the properties `RUNBOOK.md` depends on. If you're changing
`scripts/run_signal.py`, `scripts/run_execute.py`, `order_constraints/`,
`src/execution.py`, `src/killswitch.py` or `src/broker.py`, read this first —
the split between them is deliberate, not incidental.

Each invariant names the test that guards it. If you change behaviour here,
that test should be the thing that stops you.

## The signal/execution split is load-bearing

`scripts/run_execute.py` and everything it imports (`src/execution.py`,
`order_constraints/`, `src/broker.py`, `src/state_store.py`) must never import
`src/regime_model.py`, `src/backtest.py` or `src/data.py`, and must never
compute a weight, probability, or price target. All judgment lives upstream in
`scripts/run_signal.py`. The executor only reads a journaled signal and checks
arithmetic bounds on it. This is what makes it safe to run unattended on a
schedule: the part that can be wrong (the model) is not the part that is
allowed to act.

> Guarded by `tests/test_provenance.py::test_execution_path_never_imports_the_model`,
> which imports `src.execution` in a subprocess and asserts the model modules —
> and `numpy`, `scipy`, `yfinance` and every LLM client — never load.

## Logs are append-only

`journal/signals.jsonl` and `journal/orders.jsonl` are written with
`src.state_store._AppendOnlyJournal.append` only. Never edit, reorder, or
delete a line that's already there, including to "fix" a bad record — append a
correction instead. Anything that reads history (reconcile, rate limits,
turnover budgets) assumes the file is a truthful, ordered record of what
actually happened.

This is also why `tests/conftest.py` redirects the journals for the whole test
suite: a test that appends to the real one leaves a mess that cannot be cleaned
up without breaking this invariant.

> Guarded by `tests/test_provenance.py::test_journal_is_append_only`.

## Every record is self-describing

Every signal and order carries `config_hash` and `git_revision`. A decision
made today must be reproducible months later from the record alone, without
needing to know what the configuration or the codebase looked like at the time.
Both fields are stamped by the journal writer, not by callers, so a record
cannot be journaled without them or claim a hash other than the one in force.

If `git_revision` ends in `-dirty`, that reproducibility guarantee is broken
for that record — it's a signal to fix, not silence. `scripts/run_signal.py`
and a live `scripts/run_execute.py` both warn when it happens. Neither blocks
on it: the warning is for a human, and a blocked stop-loss is worse than an
unreproducible one.

> Guarded by `tests/test_provenance.py`, including
> `test_a_caller_cannot_spoof_provenance`.

## The kill switch is checked first

`state/HALT` is the first thing evaluated — rule 0 of
`order_constraints.evaluate_order`, before any other check runs, and again at
the top of `src.execution.execute` before any broker call is made. If it's set,
no other guardrail result matters and no broker call happens. Don't reorder
this.

It is checked in both places on purpose. `order_constraints` is stateless and
does no I/O, so it takes the halt reason as an argument; `src/execution.py`
reads the file. `scripts/run_execute.py` checks it a third time, before
constructing `RobinhoodBroker`, whose `__init__` authenticates — which is
itself a broker interaction. `src/execution.py` also re-reads it after the
interactive confirmation prompt, which can sit unanswered for a long time.

A halt overrides even a stop-loss, which overrides every other rule in the
pipeline. That is the intended trade-off and the one place the stop-loss does
not win: HALT means "a human needs to look at this before anything else moves",
and a stop-loss firing on stale or wrong state is exactly what a halt is for.
The cost is real — a halted system will not close a losing position — so a
halt is something to clear promptly, not to leave engaged and forget. See
`RUNBOOK.md`, "Clearing a halt".

Reading the file fails closed: an empty file, a hand-written note, malformed
JSON, or a file that cannot be read at all all count as halted. Only absence
counts as clear.

> Guarded by `tests/test_killswitch.py`, `tests/test_pipeline.py` (rule 0),
> `tests/test_execution.py::test_halt_blocks_before_any_broker_call` and
> `tests/test_run_execute_cli.py`.

## Config changes are inert until pinned

`guardrails.json`'s `expected_config_hash` must match
`src.config.content_hash()` of the configuration currently loaded, or every
order is blocked. The hash covers the *effective* values — the `MRS_*`
environment variables resolved against their defaults, per
`src.config.config_payload()` — so changing any risk limit, by editing a
default or by exporting an env var, invalidates the pin.

When you intentionally change the configuration, updating the pin is a
separate, conscious step: `python3 scripts/pin_config.py --write`. Never make
`scripts/run_signal.py` or `scripts/run_execute.py` auto-update it.

> Guarded by `tests/test_config_pin.py` and
> `tests/test_execution.py::test_unpinned_config_change_blocks_every_order`.

## Broker exceptions halt, they don't retry

`src/execution.py` engages `state/HALT` on any exception from a broker call
(paper or live) rather than retrying or swallowing it. An exception during
order submission can mean the order landed anyway; guessing which is worse than
stopping and having a human look. In that case the order journal records the
attempt with `outcome: "unknown"` and the account state is deliberately *not*
updated — the state file must not claim a fill that may not have happened.

This applies to the read-only calls too (`get_account_number`, `get_quote`,
`get_position_quantity`). A broker that is failing on reads means the system's
picture of the account is unreliable, and acting on an unreliable picture is
the thing this is meant to prevent.

> Guarded by `tests/test_execution.py::test_submit_exception_halts_and_leaves_state_untouched`,
> `test_submit_exception_is_not_retried` and `test_read_only_broker_exceptions_also_halt`.

## No LLM in the execution path

Claude may write, review, and test this code, and may be asked to analyze a
journal or diagnose a regime change after the fact. Claude must never be called
at runtime to produce a weight, a probability, or a trade decision — see
`RUNBOOK.md`, "What not to automate". If you're adding a feature that routes a
live decision through a model call, that's the line; stop and reconsider.

> Guarded by the same import-closure test as the signal/execution split, which
> asserts no LLM client is reachable from `src.execution`.

## A note on paths

An earlier draft of this document described the same invariants against a
`lib/` + `config.yaml` + `logs/` layout. The properties are unchanged; the
paths above are the ones this repository actually uses. The two substantive
differences: configuration is `MRS_*` environment variables resolved by
`src/config.py` rather than a `config.yaml` file, and the journals live in
`journal/` rather than `logs/`.
