"""Every signal and order record must be self-describing: reproducible months
later from the record alone."""

import json
import subprocess
import sys

from src.config import content_hash
from src.paths import REPO_ROOT
from src.provenance import UNKNOWN_REVISION, git_revision, is_dirty, provenance
from src.state_store import OrderJournal, SignalJournal

FORBIDDEN_IN_EXECUTION_PATH = (
    # judgment: must live upstream in run_signal.py only
    "src.regime_model",
    "src.backtest",
    "src.data",
    # the numeric/market-data stack the model needs and the executor must not
    "numpy",
    "scipy",
    "yfinance",
    # no LLM may ever be reachable from the execution path
    "anthropic",
    "openai",
    "claude_agent_sdk",
)


def test_provenance_has_both_fields():
    record = provenance()
    assert record["config_hash"] == content_hash()
    assert record["git_revision"] == git_revision()


def test_revision_is_a_sha_or_unknown():
    revision = git_revision()
    assert revision == UNKNOWN_REVISION or len(revision.split("-")[0]) == 40


def test_is_dirty_reads_the_suffix():
    assert is_dirty("abc123-dirty") is True
    assert is_dirty("abc123") is False


def test_signal_records_are_self_describing(tmp_path):
    journal = SignalJournal(tmp_path / "signals.jsonl")
    journal.append({"ticker": "SPY", "target_exposure": 0.5})
    (record,) = journal.read_all()
    assert record["config_hash"] == content_hash()
    assert record["git_revision"] == git_revision()
    assert "timestamp" in record


def test_order_records_are_self_describing(tmp_path):
    journal = OrderJournal(tmp_path / "orders.jsonl")
    journal.append({"event": "decision", "ticker": "SPY"})
    (record,) = journal.read_all()
    assert record["config_hash"] == content_hash()
    assert record["git_revision"] == git_revision()


def test_a_caller_cannot_spoof_provenance(tmp_path):
    """Provenance is stamped by the writer, so a record cannot claim another
    config_hash or revision than the one actually in force."""
    journal = SignalJournal(tmp_path / "signals.jsonl")
    journal.append({"ticker": "SPY", "config_hash": "fake", "git_revision": "fake"})
    (record,) = journal.read_all()
    assert record["config_hash"] == content_hash()
    assert record["git_revision"] == git_revision()


def test_journal_is_append_only(tmp_path):
    journal = SignalJournal(tmp_path / "signals.jsonl")
    journal.append({"ticker": "SPY", "n": 1})
    journal.append({"ticker": "SPY", "n": 2})
    journal.append({"ticker": "SPY", "n": 3})
    assert [r["n"] for r in journal.read_all()] == [1, 2, 3]
    assert journal.latest()["n"] == 3


def test_execution_path_never_imports_the_model():
    """The signal/execution split is load-bearing: importing the executor must
    not drag in anything that computes a weight, a probability or a price
    target -- nor any LLM client. See INVARIANTS.md."""
    code = (
        "import json, sys; import src.execution; "
        "print(json.dumps(sorted(sys.modules)))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    loaded = set(json.loads(result.stdout))
    leaked = sorted(m for m in FORBIDDEN_IN_EXECUTION_PATH if m in loaded)
    assert leaked == [], f"execution path pulled in {leaked}"
