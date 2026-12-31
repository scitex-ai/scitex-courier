"""Real relays on this machine: web servers, each with its own folder and one fault or one attack."""

import collections
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import scitex_courier as courier
from scitex_courier import _fetch

CHUNK = 1024
PIECE = CHUNK + 16


@pytest.fixture
def goal(world):
    return world.folder / "arrived"


def fetch(world, relays, goal, **options):
    options = {"wait": 0, "timeout": 2, **options}
    return courier.fetch(world.open(), [r.url for r in relays], goal, **options)


def restored(world, goal):
    courier.restore(world.open(), goal, world.side, world.target)
    return world.target.read_bytes() == world.source.read_bytes()


def split(world, start, parts=2):
    """Relays that have only every ``parts``-th piece each."""
    names = sorted(world.open().wanted())
    relays = []
    for part in range(parts):
        folder = world.folder / f"part-{part}"
        folder.mkdir()
        for name in names[part::parts]:
            shutil.copy(world.relay / name, folder)
        relays.append(start(folder))
    return relays


# ---- a relay that never ends ----
def drip(visit, data):
    visit.send_response(200)
    visit.send_header("Content-Length", str(PIECE))
    visit.end_headers()
    try:
        for _ in range(PIECE):
            visit.wfile.write(b"x")
            time.sleep(0.05)
    except OSError:
        visit.close_connection = True
    return False


@pytest.mark.parametrize("wait", [0, 0.5])
def test_a_relay_that_sends_a_byte_now_and_then_cannot_hold_the_fetch(world, start, goal, wait):
    # Arrange
    relay, begun = start(world.relay, drip), time.monotonic()
    # Act
    world.incomplete(lambda: fetch(world, [relay], goal, wait=wait, timeout=0.5))
    # Assert
    assert time.monotonic() - begun < 10


def test_a_low_limit_of_our_own_is_no_reason_to_give_up(make_world, start, goal):
    # Arrange
    world = make_world(3 * CHUNK)
    relay = start(world.relay)
    # Act
    fetch(world, [relay], goal, limit=PIECE, wait=0.1, timeout=0.2)  # a piece takes a second
    # Assert
    assert restored(world, goal)


def test_a_slow_but_steady_relay_is_not_given_up(make_world, start, goal):
    # Arrange
    world, chunk = make_world(3 * 128 * 1024), 128 * 1024
    folders = world.folder / "large-relay", world.folder / "large-side"
    sealed = courier.seal(world.source, *folders, chunk=chunk)

    def slow(visit, data):  # 100 KiB in a second, so that a piece takes longer than all the patience below
        visit.send_response(200)
        visit.send_header("Content-Length", str(len(data)))
        visit.end_headers()
        for i in range(0, len(data), 8192):
            visit.wfile.write(data[i : i + 8192])
            time.sleep(0.08)
        return False

    # Act
    delivery = world.open(message=world.wrap("a", sealed))
    counts = courier.fetch(delivery, [start(folders[0], slow).url], goal, wait=0.4, timeout=0.15)
    # Assert
    assert list(counts.values()) == [sealed.relayed]


def test_a_relay_that_sends_only_rubbish_runs_out_of_patience(make_world, start, goal):
    # Arrange
    world = make_world(150 * CHUNK)

    def rubbish(visit, data):  # faster than what counts as slow, for four seconds
        time.sleep(0.03)
        return b"x" * PIECE

    relay = start(world.relay, rubbish)
    # Act
    world.incomplete(lambda: fetch(world, [relay], goal, wait=0.3, timeout=0.1))
    # Assert
    assert len(relay.asked) < 75


def test_a_low_limit_counts_for_all_relays_together(make_world, start, goal):
    # Arrange
    world = make_world(4 * CHUNK)
    relays = split(world, start, 3)
    # Act
    fetch(world, relays, goal, limit=PIECE, wait=0.1, timeout=0.2)
    # Assert
    assert restored(world, goal)


@pytest.mark.parametrize("wait", [1e10, float("inf")])
def test_a_very_long_wait_is_possible(world, start, goal, wait):
    # Arrange
    relay = start(world.relay)
    # Act
    fetch(world, [relay], goal, wait=wait)
    # Assert
    assert restored(world, goal)


# ---- the pieces arrive ----
def test_the_file_comes_back_from_one_relay(world, start, goal):
    # Arrange
    relay = start(world.relay)
    # Act
    fetch(world, [relay], goal)
    # Assert
    assert restored(world, goal)


def test_relays_that_each_have_a_part_complete_each_other(world, start, goal):
    # Arrange
    relays = split(world, start, 3)
    # Act
    counts = fetch(world, relays, goal, wait=5)
    # Assert
    assert (restored(world, goal), sorted(counts.values())) == (True, [3, 3, 4])


def test_a_file_without_relayed_pieces_needs_no_relay(make_world, start, goal):
    # Arrange
    world, relay = make_world(10), start(Path("/nonexistent"))
    # Act
    counts = fetch(world, [relay], goal)
    # Assert
    assert (counts, relay.asked) == ({relay.url: 0}, [])


def test_pieces_that_reach_the_relay_later_are_waited_for(world, start, goal):
    # Arrange
    late = world.folder / "late"
    late.mkdir()
    relay = start(late)
    threading.Timer(0.5, lambda: [shutil.copy(p, late) for p in world.relay.iterdir()]).start()
    # Act
    fetch(world, [relay], goal, wait=10)
    # Assert
    assert restored(world, goal)


def test_the_progress_ends_with_all_pieces(world, start, goal):
    # Arrange
    seen = []
    # Act
    fetch(world, [start(world.relay)], goal, progress=lambda *numbers: seen.append(numbers))
    # Assert
    assert (seen[0], seen[-1], seen == sorted(seen)) == ((0, 10), (10, 10), True)


# ---- what a relay learns ----
def test_the_order_of_the_requests_is_not_the_order_in_the_file(make_world, start, goal):
    # Arrange
    world = make_world(40 * CHUNK)
    relay = start(world.relay)
    # Act
    fetch(world, [relay], goal)
    # Assert
    assert (relay.asked == sorted(relay.asked), relay.asked == world.open().wanted()) == (True, False)


# ---- going on after a break ----
def test_a_second_call_asks_only_for_what_is_not_there(world, start, goal):
    # Arrange
    first, second = split(world, start)
    world.incomplete(lambda: fetch(world, [first], goal))
    # Act
    fetch(world, [second], goal)
    # Assert
    assert (restored(world, goal), set(first.asked) & {p.name for p in second.folder.iterdir()}) == (
        True,
        set(first.asked) - {p.name for p in first.folder.iterdir()},
    )


@pytest.mark.parametrize("harm", [lambda p: p.write_bytes(b"x" * PIECE), lambda p: p.write_bytes(b""), os.unlink])
def test_a_damaged_piece_in_the_folder_is_fetched_again(world, start, goal, harm):
    # Arrange
    relay = start(world.relay)
    fetch(world, [relay], goal)
    harm(sorted(goal.iterdir())[4])
    relay.asked.clear()
    # Act
    fetch(world, [relay], goal)
    # Assert
    assert (restored(world, goal), len(relay.asked)) == (True, 1)


def test_a_line_that_breaks_in_every_third_piece_is_overcome(world, start, goal):
    # Arrange
    def broken(handler, data):
        if len(handler.server.asked) % 3:
            return data
        handler.answer(200, data[:500], length=PIECE)
        handler.close_connection = True
        return False

    # Act
    fetch(world, [start(world.relay, broken)], goal, wait=10)
    # Assert
    assert restored(world, goal)


def test_a_relay_that_closes_idle_connections_loses_nothing(world, start, goal):
    # Arrange
    def closing(handler, data):
        handler.close_connection = True  # without a header that says so
        return data

    # Act
    fetch(world, [start(world.relay, closing)], goal)
    # Assert
    assert restored(world, goal)


def test_a_killed_program_goes_on_where_it_stopped(make_world, start, goal):
    # Arrange
    world = make_world(60 * CHUNK)
    relay = start(world.relay)
    code = (
        "import json, sys, scitex_courier as c\n"
        "d = c.unwrap(json.load(open('m')), 'a', 'a', open('p', 'rb').read())\n"
        "c.fetch(d, [sys.argv[1]], 'arrived', limit=20000)\n"
    )
    (world.folder / "m").write_text(json.dumps(world.message))
    (world.folder / "p").write_bytes(world.public["sender"])
    env = {**os.environ, "PYTHONPATH": str(Path(courier.__file__).parents[1])}
    program = subprocess.Popen([sys.executable, "-c", code, relay.url], cwd=world.folder, env=env)
    deadline = time.monotonic() + 20
    while len(relay.asked) < 10 and time.monotonic() < deadline:
        time.sleep(0.02)
    program.send_signal(signal.SIGKILL)
    program.wait()
    before = len(relay.asked)
    # Act
    fetch(world, [relay], goal)
    # Assert
    assert (restored(world, goal), len(relay.asked) - before <= 61 - before + 2) == (True, True)


# ---- relays that lie, stall or are gone ----
def test_a_changed_piece_is_never_saved_and_is_named(world, start, goal):
    # Arrange
    relay = start(world.relay, lambda _, data: bytes([data[0] ^ 1]) + data[1:])
    # Act
    found = world.incomplete(lambda: fetch(world, [relay], goal))
    # Assert
    assert (found, list(goal.iterdir())) == ((0, 10), [])


def test_a_relay_that_swaps_two_pieces_is_noticed(world, start, goal):
    # Arrange
    names = sorted(world.open().wanted())
    swap = {names[0]: names[1], names[1]: names[0]}

    def swapped(handler, data):
        name = handler.path.rpartition("/")[2]
        return (world.relay / swap[name]).read_bytes() if name in swap else data

    # Act
    found = world.incomplete(lambda: fetch(world, [start(world.relay, swapped)], goal))
    # Assert
    assert found == (0, 2)


def test_an_honest_relay_makes_up_for_a_lying_one(world, start, goal):
    # Arrange
    liar = start(world.relay, lambda _, data: bytes([data[0] ^ 1]) + data[1:])
    # Act
    counts = fetch(world, [liar, start(world.relay)], goal, wait=5)
    # Assert
    assert (restored(world, goal), counts[liar.url]) == (True, 0)


@pytest.mark.parametrize("length", [0, PIECE - 1, PIECE + 1, 10**12])
def test_an_answer_of_another_size_is_refused(world, start, goal, length):
    # Arrange
    def odd(handler, _):
        handler.answer(200, b"x" * min(length, PIECE + 1), length=length)
        return False

    # Act
    found = world.incomplete(lambda: fetch(world, [start(world.relay, odd)], goal))
    # Assert
    assert found == (10, 0)


def test_an_endless_answer_is_cut_off(world, start, goal):
    # Arrange
    def endless(handler, _):
        handler.wfile.write(b"HTTP/1.1 200 OK\r\n\r\n")
        while True:
            handler.wfile.write(b"x" * 65536)

    # Act
    found = world.incomplete(lambda: fetch(world, [start(world.relay, endless)], goal))
    # Assert
    assert found == (10, 0)


def test_a_redirect_is_not_followed(world, start, goal):
    # Arrange
    elsewhere = start(world.relay)

    def redirect(handler, _):
        handler.send_response(302)
        handler.send_header("Location", elsewhere.url + handler.path.rpartition("/")[2])
        handler.send_header("Content-Length", "0")
        handler.end_headers()
        return False

    # Act
    world.incomplete(lambda: fetch(world, [start(world.relay, redirect)], goal))
    # Assert
    assert elsewhere.asked == []


def test_a_relay_that_is_gone_does_not_stop_the_others(world, start, goal):
    # Arrange
    gone = start(world.relay)
    gone.shutdown()
    gone.server_close()
    # Act
    fetch(world, [gone, start(world.relay)], goal)
    # Assert
    assert restored(world, goal)


def test_a_relay_that_trickles_does_not_hold_up_the_end(world, start, goal):
    # Arrange
    def trickle(handler, data):
        handler.send_response(200)
        handler.send_header("Content-Length", str(PIECE))
        handler.end_headers()
        for byte in data:
            handler.wfile.write(bytes([byte]))
            time.sleep(0.2)
        return False

    begun = time.monotonic()
    # Act
    fetch(world, [start(world.relay, trickle), start(world.relay)], goal, timeout=0.5, wait=5)
    # Assert
    assert (restored(world, goal), time.monotonic() - begun < 5) == (True, True)


def test_what_counts_as_there_is_on_the_disk_when_time_runs_out(make_world, start, goal):
    # Arrange
    world = make_world(200 * CHUNK)
    names = world.open().wanted()

    def slow(handler, data):
        time.sleep(0.002)
        return data if len(handler.server.asked) < 100 else None

    # Act
    missing, _ = world.incomplete(lambda: fetch(world, [start(world.relay, slow), start(world.relay, slow)], goal))
    # Assert
    assert len(list(goal.iterdir())) == len(names) - missing


# ---- limits and wrong use ----
def test_the_next_piece_is_found_quickly_among_very_many():
    # Arrange
    many = 200_000
    shared = _fetch._Round({str(i): i for i in range(many)}, ["relay"], 1, PIECE)
    begun = time.monotonic()
    # Act
    for name in shared.one_pass():
        del shared.left[name], shared.flying[name]
    # Assert
    assert (shared.left, time.monotonic() - begun < 5) == ({}, True)


def test_the_speed_limit_holds_for_all_relays_together(world, start, goal):
    # Arrange
    relays, begun = [start(world.relay), start(world.relay)], time.monotonic()
    # Act
    fetch(world, relays, goal, limit=10 * PIECE)
    # Assert
    assert 0.8 < time.monotonic() - begun < 3


def test_a_piece_that_cannot_be_saved_is_a_fault_on_this_side(world, start, goal):
    # Arrange
    goal.mkdir()
    names = world.open().wanted()
    (goal / names[0]).mkdir()  # a folder in the place of a piece: it cannot be saved
    # Act
    why = world.refused(OSError, lambda: fetch(world, [start(world.relay)], goal))
    # Assert
    assert names[0] in why


def test_no_unfinished_piece_stays_behind(world, start, goal):
    # Arrange
    relay = start(world.relay)
    # Act
    fetch(world, [relay, start(world.relay)], goal)
    # Assert
    assert collections.Counter(p.name for p in goal.iterdir()) == collections.Counter(world.open().wanted())


@pytest.mark.parametrize(
    "source", ["file:///etc", "ftp://a/b", "relay:8000", "http://", "http://u:p@a/", "http://a/?q"]
)
def test_only_plain_web_addresses_are_accepted(world, goal, source):
    # Arrange
    delivery = world.open()
    # Act
    why = world.refused(ValueError, lambda: courier.fetch(delivery, [source], goal))
    # Assert
    assert "address" in why


@pytest.mark.parametrize("options", [{"limit": 0}, {"wait": -1}, {"timeout": 0}])
def test_senseless_numbers_are_refused(world, goal, options):
    # Arrange
    delivery = world.open()
    # Act
    why = world.refused(ValueError, lambda: courier.fetch(delivery, ["http://a/"], goal, **options))
    # Assert
    assert "above 0" in why
