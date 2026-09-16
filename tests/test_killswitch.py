import json

from src.killswitch import NO_REASON, clear_halt, engage_halt, read_halt


def test_absent_file_means_not_halted(tmp_path):
    assert read_halt(tmp_path / "HALT") is None


def test_engage_then_read(tmp_path):
    path = tmp_path / "HALT"
    engage_halt("broker went sideways", path=path)
    halt = read_halt(path)
    assert halt is not None
    assert halt.reason == "broker went sideways"
    assert halt.engaged_at is not None
    assert "broker went sideways" in halt.describe()


def test_engage_keeps_the_first_cause(tmp_path):
    path = tmp_path / "HALT"
    engage_halt("first cause", path=path)
    returned = engage_halt("later symptom", path=path)
    assert returned.reason == "first cause"
    assert read_halt(path).reason == "first cause"


def test_hand_touched_empty_file_still_halts(tmp_path):
    path = tmp_path / "HALT"
    path.touch()
    halt = read_halt(path)
    assert halt is not None
    assert halt.reason == NO_REASON


def test_plain_text_file_still_halts(tmp_path):
    path = tmp_path / "HALT"
    path.write_text("stood down by hand\nsecond line ignored\n")
    assert read_halt(path).reason == "stood down by hand"


def test_non_dict_json_still_halts(tmp_path):
    path = tmp_path / "HALT"
    path.write_text(json.dumps(["halted"]))
    assert read_halt(path) is not None


def test_unreadable_file_fails_closed(tmp_path):
    """A halt we cannot read must still halt -- failing open defeats the switch."""
    path = tmp_path / "HALT"
    path.mkdir()  # a directory: exists(), but read_text() raises OSError
    halt = read_halt(path)
    assert halt is not None
    assert "could not be read" in halt.reason


def test_clear(tmp_path):
    path = tmp_path / "HALT"
    assert clear_halt(path) is False
    engage_halt("temporary", path=path)
    assert clear_halt(path) is True
    assert read_halt(path) is None
