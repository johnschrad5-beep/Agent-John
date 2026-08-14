# Agent-John

A scheduled runner that computes a trading signal, journals it, and (in `alert`/`paper`
mode) simulates or would-be-executes an order behind guardrails and a kill switch.

- `RUNBOOK.md` -- operating instructions: modes, daily operation, the kill switch,
  guardrails, exit codes, and known gaps to close before going live.
- `CLAUDE.md` -- the invariants the runbook depends on (signal/execution split,
  append-only logs, config pinning, halt-on-broker-exception).

```
pip install -r requirements.txt
python3 -m pytest tests/
./scripts/daily.sh SPY alert
```
