"""The receiver from the notice to the restored file, over real web servers on this machine."""

import contextlib
import hashlib
import json
import socket
import threading
import time

import pytest

import scitex_courier as courier
from scitex_courier import _fragments


class Pair:
    """A sender with a desk and a server, and the device a with its inbox."""

    def __init__(self, world, run):
        self.world, self.file_id = world, world.sealed.file_id
        self.desk = courier.Desk(world.folder / "desk", world.folder / "sender")
        self.desk.hold(world.sealed, {"a": world.public["a"]})
        self.server = run(courier.PieceServer("127.0.0.1", 0, relay=world.relay, side=world.side, desk=self.desk))
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        self.inbox = courier.Inbox(world.folder / "inbox", "a", world.folder / "a", world.public["sender"])
        self.notice = courier.announce(world.sealed, world.relay, world.folder / "sender")
        self.inbox.take(self.notice)

    def receive(self, relays=None, **options):
        options = {"wait": 0, "timeout": 5, **options}
        return self.inbox.receive(self.file_id, relays or [self.address + "/pieces"], self.address, **options)

    def state(self):
        return self.inbox.status(self.file_id)["state"]

    def events(self, side="inbox"):
        return [event["event"] for event in getattr(self, side).log.last()]


@pytest.fixture
def run():
    """Start a server; it is stopped after the test."""
    servers = []

    def _run(server):
        servers.append(server)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        return server

    yield _run
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
def pair(world, run):
    return Pair(world, run)


def test_the_file_arrives_and_both_sides_know_it(pair):
    # Arrange
    before = pair.state()
    # Act
    path = pair.receive()
    # Assert
    assert (
        path.read_bytes() == pair.world.source.read_bytes(),
        before,
        pair.state(),
        pair.desk.states(pair.file_id),
    ) == (
        True,
        "fetching",
        "restored",
        {"a": "released"},
    )


def test_both_logs_tell_what_happened(pair):
    # Arrange
    pair.receive()
    # Act
    logs = pair.events("desk"), pair.events("inbox")
    # Assert
    assert logs == (["held", "key_given"], ["notice_taken", "pieces_arrived", "key_arrived", "restored"])


def test_the_logs_hold_no_key(pair):
    # Arrange
    pair.receive()
    # Act
    text = json.dumps([pair.desk.log.last(), pair.inbox.log.last()])
    # Assert
    assert (pair.world.sealed.key.hex() in text, "secret-name" in text) == (False, False)


def test_the_key_is_not_asked_for_before_all_pieces_are_here(pair):
    # Arrange
    lost = sorted(pair.world.relay.iterdir())[0]
    data = lost.read_bytes()
    lost.unlink()
    pair.world.incomplete(pair.receive)
    early = pair.state(), pair.desk.states(pair.file_id)["a"]
    lost.write_bytes(data)
    # Act
    pair.receive()
    # Assert
    assert (early, pair.state()) == (("fetching", "waiting"), "restored")


def test_a_cancelled_device_has_the_pieces_but_no_file(pair):
    # Arrange
    pair.desk.cancel(pair.file_id, "a")
    # Act
    why = pair.world.refused(courier.Refused, pair.receive)
    # Assert
    assert (why, pair.state(), (pair.world.folder / "inbox" / pair.file_id / "restored").exists()) == (
        "cancelled",
        "refused",
        False,
    )


def test_a_refusal_is_forgotten_when_the_desk_gives_the_key_after_all(pair, monkeypatch):
    # Arrange
    give = pair.desk.answer

    def refuse(request):
        raise courier.Refused("expired")

    pair.desk.answer = refuse
    pair.world.refused(courier.Refused, pair.receive)
    pair.desk.answer = give
    before = pair.state()
    # Act
    pair.receive()
    # Assert
    assert (before, pair.state()) == ("refused", "restored")


def test_a_piece_that_rots_after_it_arrived_is_fetched_again(pair, monkeypatch):
    # Arrange
    real, spoiled = courier._inbox.restore, []

    def rot(delivery, relay, *more):
        if not spoiled:
            spoiled.append(sorted(relay.iterdir())[3])
            spoiled[0].write_bytes(b"x" * spoiled[0].stat().st_size)
        return real(delivery, relay, *more)

    monkeypatch.setattr(courier._inbox, "restore", rot)
    # Act
    path = pair.receive()
    # Assert
    assert path.read_bytes() == pair.world.source.read_bytes()


def test_a_new_program_goes_on_with_the_same_folder(pair):
    # Arrange
    pair.world.incomplete(lambda: pair.receive([pair.address + "/nowhere"]))
    world = pair.world
    pair.inbox = courier.Inbox(world.folder / "inbox", "a", world.folder / "a", world.public["sender"])
    # Act
    pair.receive()
    # Assert
    assert (pair.inbox.files(), pair.state()) == ([pair.file_id], "restored")


def test_receiving_twice_asks_nobody_again(pair):
    # Arrange
    first = pair.receive()
    pair.server.shutdown()
    # Act
    second = pair.receive()
    # Assert
    assert first == second


def test_a_message_for_another_file_is_refused(pair):
    # Arrange
    world = pair.world
    other = courier.seal(world.source, world.folder / "relay-2", world.folder / "side-2", chunk=1024)
    wrong = courier.wrap(other, "a", world.public["a"], world.folder / "sender")
    pair.desk.answer = lambda request: wrong
    # Act
    why = world.untrusted(pair.receive)
    # Assert
    assert "does not belong" in why


def test_a_wrong_message_does_not_block_the_right_one(pair):
    # Arrange
    world, give = pair.world, pair.desk.answer
    other = courier.seal(world.source, world.folder / "relay-2", world.folder / "side-2", chunk=1024)
    wrong = courier.wrap(other, "a", world.public["a"], world.folder / "sender")
    pair.desk.answer = lambda request: wrong
    world.untrusted(pair.receive)
    kept = (world.folder / "inbox" / pair.file_id / "message").exists()
    pair.desk.answer = give
    # Act
    pair.receive()
    # Assert
    assert (kept, pair.state()) == (False, "restored")


def test_a_wrong_message_on_the_disk_is_replaced(pair):
    # Arrange
    world = pair.world
    other = courier.seal(world.source, world.folder / "relay-2", world.folder / "side-2", chunk=1024)
    wrong = courier.wrap(other, "a", world.public["a"], world.folder / "sender")
    (world.folder / "inbox" / pair.file_id / "message").write_text(json.dumps(wrong))
    # Act
    pair.receive()
    # Assert
    assert pair.state() == "restored"


@pytest.mark.parametrize("index", [0, 1])
def test_a_side_piece_forged_with_the_key_is_fetched_anew(pair, index):
    # Arrange
    sealed = pair.world.sealed
    piece = pair.world.side / sealed.side[index]
    right = piece.read_bytes()
    piece.write_bytes(_fragments._Cipher(sealed).close(index, b"y" * sealed.chunk))
    pair.world.untrusted(pair.receive)
    piece.write_bytes(right)
    # Act
    path = pair.receive()
    # Assert
    assert path.read_bytes() == pair.world.source.read_bytes()


def test_a_relay_piece_forged_with_the_key_is_fetched_anew(pair, monkeypatch):
    # Arrange
    sealed, real, forged = pair.world.sealed, courier._inbox.restore, []

    def forge(delivery, relay, *more):
        if not forged:
            index = len(sealed.side)
            forged.append(relay / _fragments._Cipher(sealed).name(index))
            forged[0].write_bytes(_fragments._Cipher(sealed).close(index, b"y" * sealed.chunk))
        return real(delivery, relay, *more)

    monkeypatch.setattr(courier._inbox, "restore", forge)
    # Act
    path = pair.receive()
    # Assert
    assert path.read_bytes() == pair.world.source.read_bytes()


def test_an_expired_message_of_another_file_is_not_a_refusal_of_this_one(pair, monkeypatch):
    # Arrange
    world = pair.world
    other = courier.seal(world.source, world.folder / "relay-2", world.folder / "side-2", chunk=1024)
    soon = int(time.time()) + 2
    old = courier.wrap(other, "a", world.public["a"], world.folder / "sender", expires=soon)
    pair.desk.answer = lambda request: old
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 10)
    # Act
    why = world.untrusted(pair.receive)
    # Assert
    assert ("does not belong" in why, pair.state()) == (True, "complete")


def test_a_desk_that_does_not_know_the_file_is_no_refusal(pair):
    # Arrange
    def unknown(request):
        raise courier.Untrusted("not a request of a device of this file")

    pair.desk.answer = unknown
    # Act
    why = pair.world.refused(ConnectionError, pair.receive)
    # Assert
    assert ("does not know this file" in why, pair.state()) == (True, "complete")


def test_a_desk_that_sends_a_byte_now_and_then_cannot_hold_the_inbox(pair):
    # Arrange
    listener = socket.create_server(("127.0.0.1", 0))

    def drip():
        line, _ = listener.accept()
        with contextlib.suppress(OSError):
            line.sendall(b"HTTP/1.1 200 OK\r\nX: ")
            while True:
                line.sendall(b"x")
                time.sleep(0.05)

    threading.Thread(target=drip, daemon=True).start()
    desk = f"http://127.0.0.1:{listener.getsockname()[1]}"
    begun = time.monotonic()
    # Act
    pair.world.refused(
        OSError, lambda: pair.inbox.receive(pair.file_id, [pair.address + "/pieces"], desk, wait=0, timeout=0.5)
    )
    # Assert
    assert time.monotonic() - begun < 10


def test_the_log_does_not_tell_the_hash_of_the_file(pair):
    # Arrange
    pair.receive()
    # Act
    text = json.dumps(pair.inbox.log.last())
    # Assert
    assert hashlib.sha256(pair.world.source.read_bytes()).hexdigest() not in text


def test_a_desk_that_is_gone_is_a_broken_line(pair):
    # Arrange
    gone = "http://127.0.0.1:9"
    # Act
    pair.world.refused(OSError, lambda: pair.inbox.receive(pair.file_id, [pair.address + "/pieces"], gone, wait=0))
    # Assert
    assert (pair.state(), pair.events()[-1]) == ("complete", "stopped")


def test_a_notice_from_somebody_else_is_not_taken(world):
    # Arrange
    inbox = courier.Inbox(world.folder / "inbox", "a", world.folder / "a", world.public["sender"])
    forged = courier.announce(world.sealed, world.relay, world.folder / "b")
    # Act
    world.untrusted(lambda: inbox.take(forged))
    # Assert
    assert inbox.files() == []


@pytest.mark.parametrize("name", ["", "..", "0" * 32, None])
def test_an_unknown_file_has_no_status(pair, name):
    # Arrange
    inbox = pair.inbox
    # Act
    why = pair.world.refused(KeyError, lambda: inbox.status(name))
    # Assert
    assert "no notice" in why
