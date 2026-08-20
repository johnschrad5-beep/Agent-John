from src.cli import main


def test_backtest_synthetic_runs_end_to_end(capsys):
    rc = main(["backtest", "--model", "gaussian", "--states", "3", "--seed", "1"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "data source        : synthetic" in out
    assert "Sharpe" in out


def test_backtest_jump_model_runs(capsys):
    rc = main(["backtest", "--model", "jump", "--states", "2", "--seed", "2"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "model               : jump, 2 states" in out


def test_backtest_unknown_ticker_falls_back_to_synthetic(capsys):
    rc = main(["backtest", "--ticker", "NOT-A-REAL-TICKER-XYZ", "--seed", "1"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "synthetic" in out
