"""The log must not fill the disk, and must be readable after a crash."""

import json

from scitex_courier._log import Log


def test_the_log_stays_under_twice_its_limit(tmp_path):
    # Arrange
    log = Log(tmp_path / "log", most=1000)
    # Act
    for number in range(500):
        log.write("event", number=number)
    # Assert
    assert (sum(p.stat().st_size for p in tmp_path.iterdir()) <= 2000, log.last(1)[0]["number"]) == (True, 499)


def test_the_newest_events_come_from_both_files(tmp_path):
    # Arrange
    log = Log(tmp_path / "log", most=300)
    for number in range(20):
        log.write("event", number=number)
    # Act
    numbers = [event["number"] for event in log.last(6)]
    # Assert
    assert numbers == [14, 15, 16, 17, 18, 19]


def test_a_torn_line_is_left_out(tmp_path):
    # Arrange
    log = Log(tmp_path / "log")
    log.write("first")
    with open(tmp_path / "log", "a") as f:
        f.write('{"at": 1, "ev\\n')
    # Act
    events = [event["event"] for event in log.last()]
    # Assert
    assert events == ["first"]


def test_a_line_break_in_a_name_makes_no_second_entry(tmp_path):
    # Arrange
    log = Log(tmp_path / "log")
    # Act
    log.write("event", why="a\n" + json.dumps({"at": 0, "event": "forged"}))
    # Assert
    assert len(log.last()) == 1


def test_only_the_owner_can_read_the_log(tmp_path):
    # Arrange
    log = Log(tmp_path / "log")
    # Act
    log.write("event")
    # Assert
    assert (tmp_path / "log").stat().st_mode & 0o077 == 0
