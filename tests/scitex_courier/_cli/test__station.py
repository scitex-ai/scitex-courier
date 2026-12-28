"""The commands with a desk and an inbox; the servers run as programs of their own."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import scitex_courier as courier
from scitex_courier._cli import _station


class Station:
    """A sender that offered a file to a and b, and its server."""

    def __init__(self, desk, start_program):
        self.desk, self.folder = desk, desk.folder
        self.notice, self.place = desk.folder / "f.notice", desk.folder / "desk"
        named = [part for name in ("a", "b") for part in ("--device", f"{name}={desk.public[name]}")]
        paths = ("--desk", self.place, "--relay", desk.relay, "--side", desk.side, "--notice", self.notice)
        done = desk.run(
            "offer-file", desk.source, *paths, "--sender", desk.key["sender"], "--chunk", 1024, *named, "--json"
        )
        assert done.exit_code == 0, done.output
        self.file_id = json.loads(done.stdout)["file_id"]
        given = ("--relay", desk.relay, "--side", desk.side, "--desk", self.place, "--sender", desk.key["sender"])
        self.address = start_program("serve-pieces", "--port", 0, *given)
        self.start_program = start_program

    def cancel(self, device="a", *more):
        who = ("--desk", self.place, "--sender", self.desk.key["sender"])
        return self.desk.run("cancel-device", self.file_id, device, *who, "--json", *more)

    def receive(self, *more):
        who = ("--device", "a", "--key", self.desk.key["a"], "--sender", self.desk.public["sender"])
        where = ("--inbox", self.folder / "inbox", "--source", self.address + "/pieces", "--desk", self.address)
        return self.desk.run("receive-file", self.notice, *who, *where, "--wait", 0, "--json", *more)


@pytest.fixture
def start_program():
    """Run a server command as a program; gives its address."""
    programs = []

    def _start(*arguments):
        env = {**os.environ, "PYTHONPATH": str(Path(courier.__file__).parents[1]), "PYTHONUNBUFFERED": "1"}
        command = [sys.executable, "-m", "scitex_courier", *map(str, arguments)]
        programs.append(subprocess.Popen(command, env=env, stdout=subprocess.PIPE, text=True))
        return json.loads(programs[-1].stdout.readline().partition(": ")[2])

    yield _start
    for program in programs:
        program.terminate()
        program.communicate()


@pytest.fixture
def station(desk, start_program):
    return Station(desk, start_program)


def test_an_offered_file_arrives(station):
    # Arrange
    source = station.desk.source
    # Act
    done = station.receive()
    # Assert
    assert Path(json.loads(done.stdout)["path"]).read_bytes() == source.read_bytes()


def test_a_cancelled_device_is_refused(station):
    # Arrange
    cancelled = station.cancel()
    # Act
    done = station.receive()
    # Assert
    assert (cancelled.exit_code, done.exit_code, "cancelled" in done.stderr) == (0, 5, True)


def test_too_late_to_cancel_has_its_own_exit_code(station):
    # Arrange
    station.receive()
    # Act
    done = station.cancel()
    # Assert
    assert (done.exit_code, json.loads(done.stdout)["cancelled"]) == (5, False)


def test_a_dry_run_of_cancelling_cancels_nothing(station):
    # Arrange
    dry = station.cancel("a", "--dry-run")
    # Act
    done = station.receive()
    # Assert
    assert (json.loads(dry.stdout)["state"], done.exit_code) == ("waiting", 0)


def test_missing_pieces_are_named(station):
    # Arrange
    lost = sorted(station.desk.relay.iterdir())[0]
    lost.unlink()
    # Act
    done = station.receive()
    # Assert
    assert (done.exit_code, json.loads(done.stdout)["missing"]) == (3, [lost.name])


def test_the_status_program_shows_both_sides(station):
    # Arrange
    station.receive()
    inbox = ("--inbox", station.folder / "inbox", "--device", "a", "--key", station.desk.key["a"])
    desk = ("--desk", station.place, "--desk-key", station.desk.key["sender"])
    address = station.start_program(
        "serve-status", "--port", 0, *inbox, "--sender", station.desk.public["sender"], *desk
    )
    # Act
    code = "import sys, urllib.request as u; print(u.urlopen(sys.argv[1]).read().decode())"
    shown = json.loads(subprocess.check_output([sys.executable, "-c", code, address + "/status"], text=True))
    # Assert
    assert (shown["incoming"][station.file_id]["state"], shown["outgoing"][station.file_id]) == (
        "restored",
        {"a": "released", "b": "waiting"},
    )


@pytest.mark.parametrize(
    "arguments",
    [
        ("serve-pieces", "--port", 0),
        ("serve-pieces", "--port", 0, "--desk", "."),
        ("serve-status", "--port", 0),
        ("serve-status", "--port", 0, "--inbox", "."),
    ],
)
def test_a_server_without_all_it_needs_does_not_start(run, arguments):
    # Arrange
    command = arguments
    # Act
    done = run(*command)
    # Assert
    assert done.exit_code == 2


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write everywhere")
def test_an_offer_that_fails_leaves_nothing_behind(desk):
    # Arrange
    place = desk.folder / "desk"
    place.mkdir(mode=0o500)
    paths = ("--desk", place, "--relay", desk.relay, "--side", desk.side, "--notice", desk.folder / "n")
    # Act
    done = desk.run(
        "offer-file", desk.source, *paths, "--sender", desk.key["sender"], "--device", f"a={desk.public['a']}"
    )
    # Assert
    left = [*desk.relay.iterdir(), *desk.side.iterdir()]
    assert (done.exit_code, left, (desk.folder / "n").exists()) == (1, [], False)


def test_a_notice_is_never_replaced(station):
    # Arrange
    desk, before = station.desk, station.notice.read_bytes()
    paths = ("--desk", station.place, "--relay", desk.relay, "--side", desk.side, "--notice", station.notice)
    # Act
    done = desk.run(
        "offer-file", desk.source, *paths, "--sender", desk.key["sender"], "--device", f"a={desk.public['a']}"
    )
    # Assert
    assert (done.exit_code, station.notice.read_bytes() == before) == (2, True)


@pytest.mark.parametrize(("passed", "word", "code"), [(True, "PASS", 0), (False, "FAIL", 1)])
def test_the_trials_of_the_machine_give_the_exit_code(desk, monkeypatch, passed, word, code):
    # Arrange
    facts = {"machine": "m", "system": "s", "python": "3", "file_mib": 8, "peak_memory_mib": 1, "passed": passed}
    facts["trials"] = [{"trial": "t", "passed": passed, "result": "r"}]
    monkeypatch.setattr(_station, "check_machine", lambda folder, size: facts)
    # Act
    done = desk.run("check-machine")
    # Assert
    assert (done.exit_code, done.stdout.split()[0]) == (code, word)
