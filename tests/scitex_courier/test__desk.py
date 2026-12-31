"""The sender's desk: who gets the key, until when a device can be cancelled, and what a notice gives away."""

import dataclasses
import json
import math
import multiprocessing
import time

import pytest

import scitex_courier as courier
from scitex_courier import _keys


@pytest.fixture
def desk(world):
    return courier.Desk(world.folder / "desk", world.folder / "sender")


@pytest.fixture
def held(world, desk):
    """The desk holds the messages for a and b."""
    desk.hold(world.sealed, {name: world.public[name] for name in ("a", "b")})
    return desk


def ask(world, device="a", key=None):
    return courier.request_key(world.sealed.file_id, device, world.folder / (key or device))


def soon():
    """A time limit that is over after one or two seconds."""
    return math.ceil(time.time()) + 1


# ---- the key is given out ----
def test_a_device_that_asks_can_restore_the_file(world, held):
    # Arrange
    message = held.answer(ask(world))
    # Act
    world.restore(world.open(message=message))
    # Assert
    assert world.target.read_bytes() == world.source.read_bytes()


def test_the_answer_can_be_asked_for_again(world, held):
    # Arrange
    first = held.answer(ask(world))
    # Act
    second = held.answer(ask(world))
    # Assert
    assert first == second


def test_the_desk_keeps_no_key_of_the_file(world, held):
    # Arrange
    key = world.sealed.key
    # Act
    kept = b"".join(p.read_bytes() for p in (world.folder / "desk").rglob("*") if p.is_file())
    # Assert
    assert (key in kept, key.hex().encode() in kept) == (False, False)


def test_the_states_tell_who_has_the_key(world, held):
    # Arrange
    held.answer(ask(world))
    # Act
    states = held.states(world.sealed.file_id)
    # Assert
    assert (states, held.files()) == ({"a": "released", "b": "waiting"}, [world.sealed.file_id])


# ---- the key is not given out ----
def test_a_cancelled_device_never_gets_the_key(world, held):
    # Arrange
    cancelled = held.cancel(world.sealed.file_id, "a")
    # Act
    why = world.refused(courier.Refused, lambda: held.answer(ask(world)))
    # Assert
    assert (cancelled, why) == (True, "cancelled")


def test_cancelling_deletes_the_only_message(world, held):
    # Arrange
    place = world.folder / "desk" / world.sealed.file_id
    # Act
    held.cancel(world.sealed.file_id, "a")
    # Assert
    assert sorted(p.name for p in place.iterdir()) == ["b.message", "states"]


def test_the_other_devices_do_not_notice_a_cancellation(world, held):
    # Arrange
    held.cancel(world.sealed.file_id, "a")
    # Act
    message = held.answer(ask(world, "b"))
    # Assert
    assert world.open("b", message).file_id == world.sealed.file_id


def test_after_the_key_has_left_it_is_too_late(world, held):
    # Arrange
    held.answer(ask(world))
    # Act
    cancelled = held.cancel(world.sealed.file_id, "a")
    # Assert
    assert (cancelled, held.states(world.sealed.file_id)["a"]) == (False, "released")


def test_a_fault_while_cancelling_leaves_the_device_cancelled(world, held):
    # Arrange: the message cannot be deleted, because a folder stands in its place
    message = world.folder / "desk" / world.sealed.file_id / "a.message"
    message.unlink()
    message.mkdir()
    world.refused(OSError, lambda: held.cancel(world.sealed.file_id, "a"))
    message.rmdir()
    # Act
    why = world.refused(courier.Refused, lambda: held.answer(ask(world)))
    # Assert
    assert (why, held.cancel(world.sealed.file_id, "a")) == ("cancelled", True)


@pytest.mark.parametrize("name", [None, 1, ["a"], "", "../a"])
def test_a_request_without_a_proper_name_is_only_not_a_request(world, held, name):
    # Arrange
    request = {**ask(world), "device": name}
    # Act
    why = world.untrusted(lambda: held.answer(request))
    # Assert
    assert why == world.untrusted(lambda: held.answer({**request, "file": "0" * 32}))


def test_a_name_that_is_not_there_costs_a_signature_check_too(world, held):
    # Arrange
    request = ask(world, "c", key="b")
    # Act
    world.untrusted(lambda: held.answer(request))
    # Assert: the wrong signature was noticed before the wrong name
    assert "signature" in held._strangers.last()[-1]["why"]


def test_a_message_that_no_inbox_would_take_is_not_held(world, desk):
    # Arrange
    many = dataclasses.replace(world.sealed, side=tuple(f"{i:064x}" for i in range(130_000)))
    # Act
    why = world.refused(ValueError, lambda: desk.hold(many, {"a": world.public["a"]}))
    # Assert
    assert ("too long for an inbox" in why, desk.files()) == (True, [])


def test_a_device_that_was_not_named_gets_nothing(world, desk):
    # Arrange
    desk.hold(world.sealed, {"a": world.public["a"]})
    # Act
    why = world.untrusted(lambda: desk.answer(ask(world, "b")))
    # Assert
    assert "not a request" in why


def test_nobody_can_ask_in_the_name_of_another_device(world, held):
    # Arrange
    request = ask(world, "a", key="b")
    # Act
    world.untrusted(lambda: held.answer(request))
    # Assert
    why = held._strangers.last()[-1]["why"]
    assert ("signature" in why, held.states(world.sealed.file_id)["a"]) == (True, "waiting")


def test_an_old_request_is_refused(world, held):
    # Arrange
    body = {"file": world.sealed.file_id, "device": "a", "at": int(time.time()) - 302}
    request = _keys._sign(_keys._private(world.folder / "a").signing, "request", body)
    # Act
    world.untrusted(lambda: held.answer(request))
    # Assert
    why = held._strangers.last()[-1]["why"]
    assert ("old" in why, held.states(world.sealed.file_id)["a"]) == (True, "waiting")


@pytest.mark.parametrize("request_", [None, [], {}, {"file": 1, "device": "a"}, {"file": "../desk", "device": "a"}])
def test_nonsense_is_refused(world, held, request_):
    # Arrange
    refusals = (courier.Refused, courier.Untrusted)
    # Act
    why = world.refused(refusals, lambda: held.answer(request_))
    # Assert
    assert why


@pytest.mark.parametrize("name", ["", "../a", "a/b", ".hidden", "a\n"])
def test_a_name_that_could_be_a_path_is_refused(world, desk, name):
    # Arrange
    devices = {name: world.public["a"]}
    # Act
    why = world.refused(ValueError, lambda: desk.hold(world.sealed, devices))
    # Assert
    assert "name" in why


def _cancel(folder, sender, file_id, results):
    results.put(("cancel", courier.Desk(folder, sender).cancel(file_id, "a")))


def _answer(folder, sender, request, results):
    try:
        courier.Desk(folder, sender).answer(request)
        results.put(("answer", True))
    except courier.Refused:
        results.put(("answer", False))


@pytest.mark.parametrize("turn", range(5))
def test_of_two_programs_at_once_exactly_one_wins(world, held, turn):
    # Arrange
    spawn = multiprocessing.get_context("spawn")
    results, who = spawn.Queue(), (world.folder / "desk", world.folder / "sender")
    programs = [
        spawn.Process(target=_cancel, args=(*who, world.sealed.file_id, results)),
        spawn.Process(target=_answer, args=(*who, ask(world), results)),
    ]
    # Act
    for program in programs[:: 1 if turn % 2 else -1]:
        program.start()
    outcome = dict(results.get(timeout=30) for _ in programs)
    # Assert
    assert outcome["cancel"] != outcome["answer"]


def test_strangers_cannot_push_the_real_events_out_of_the_log(world, held):
    # Arrange
    for request in ({"file": "0" * 32, "device": "a"}, ask(world, "a", key="b"), None):
        world.refused((courier.Refused, courier.Untrusted), lambda request=request: held.answer(request))
    # Act
    events = [event["event"] for event in held.log.last()]
    # Assert
    assert events == ["held"]


@pytest.mark.parametrize("change", [{"device": "zz"}, {"file": "0" * 32}, {"signature": "00"}, {}])
def test_a_stranger_does_not_learn_which_part_was_wrong(world, held, change):
    # Arrange
    request = {**ask(world, "a", key="b"), **change}
    # Act
    why = world.untrusted(lambda: held.answer(request))
    # Assert
    assert why == "not a request of a device of this file"


def test_a_desk_without_the_private_key_answers_and_cancels(world, held):
    # Arrange
    desk = courier.Desk(world.folder / "desk")
    # Act
    message = desk.answer(ask(world))
    # Assert
    assert (world.open(message=message).key, desk.cancel(world.sealed.file_id, "a")) == (world.sealed.key, False)


def test_a_desk_without_the_private_key_takes_no_file(world):
    # Arrange
    desk = courier.Desk(world.folder / "desk")
    # Act
    why = world.refused(ValueError, lambda: desk.hold(world.sealed, {"a": world.public["a"]}))
    # Assert
    assert ("no private key" in why, desk.files()) == (True, [])


def test_names_that_differ_only_in_case_are_refused(world, desk):
    # Arrange
    devices = {"a": world.public["a"], "A": world.public["b"]}
    # Act
    why = world.refused(ValueError, lambda: desk.hold(world.sealed, devices))
    # Assert
    assert "upper and lower case" in why


# ---- a time limit ----
def test_an_expired_key_is_not_given_out(world, desk, wait_until):
    # Arrange
    end = soon()
    desk.hold(world.sealed, {"a": world.public["a"]}, expires=end)
    wait_until(end)
    # Act
    why = world.refused(courier.Refused, lambda: desk.answer(ask(world)))
    # Assert
    assert (why, desk.states(world.sealed.file_id)) == ("expired", {"a": "expired"})


def test_the_receiver_refuses_an_expired_message(world, wait_until):
    # Arrange
    end = soon()
    message = courier.wrap(world.sealed, "a", world.public["a"], world.folder / "sender", expires=end)
    wait_until(end)
    # Act
    why = world.refused(courier.Expired, lambda: world.open(message=message))
    # Assert
    assert "over" in why


@pytest.mark.parametrize("step", ["restore", "fetch"])
def test_a_message_that_expires_after_it_was_opened_is_refused_too(world, wait_until, step):
    # Arrange
    end = soon() + 1
    message = courier.wrap(world.sealed, "a", world.public["a"], world.folder / "sender", expires=end)
    delivery = world.open(message=message)
    wait_until(end)
    use = {
        "restore": lambda: world.restore(delivery),
        "fetch": lambda: courier.fetch(delivery, ["http://localhost:1/"], world.relay),
    }
    # Act
    world.refused(courier.Expired, use[step])
    # Assert
    assert not world.target.exists()


@pytest.mark.parametrize("change", [lambda m: m.pop("expires"), lambda m: m.update(expires=m["expires"] + 10**6)])
def test_nobody_can_lengthen_the_time(world, change):
    # Arrange
    message = courier.wrap(world.sealed, "a", world.public["a"], world.folder / "sender", expires=int(time.time()) + 9)
    change(message)
    # Act
    why = world.untrusted(lambda: world.open(message=message))
    # Assert
    assert "signature" in why


@pytest.mark.parametrize("expires", [0, 1.5, "tomorrow", True])
def test_a_senseless_time_is_refused(world, expires):
    # Arrange
    sender = world.folder / "sender"
    # Act
    why = world.refused(ValueError, lambda: courier.wrap(world.sealed, "a", world.public["a"], sender, expires=expires))
    # Assert
    assert "future" in why


def test_a_message_without_a_time_looks_as_in_the_first_version(world):
    # Arrange
    fields = "chunk config created device file key relayed sender side signature"
    # Act
    message = world.message
    # Assert
    assert sorted(message) == fields.split()


# ---- fetching before the key is there ----
def notice(world):
    return courier.announce(world.sealed, world.relay, world.folder / "sender")


def test_a_device_fetches_everything_before_it_asks_for_the_key(world, held, start):
    # Arrange
    arrived = world.folder / "arrived"
    known = courier.read_notice(notice(world), world.public["sender"])
    courier.fetch(known, [start(world.relay).url], arrived, wait=0)
    before = held.states(world.sealed.file_id)["a"]
    # Act
    courier.restore(world.open(message=held.answer(ask(world))), arrived, world.side, world.target)
    # Assert
    assert (before, world.target.read_bytes() == world.source.read_bytes()) == ("waiting", True)


def test_a_damaged_piece_is_noticed_without_the_key(world, start):
    # Arrange
    known = courier.read_notice(notice(world), world.public["sender"])
    relay = start(world.relay, lambda _, data: bytes([data[0] ^ 1]) + data[1:])
    # Act
    found = world.incomplete(lambda: courier.fetch(known, [relay.url], world.folder / "arrived", wait=0))
    # Assert
    assert found == (0, len(known.pieces))


def test_a_notice_gives_away_neither_the_key_nor_the_order(world):
    # Arrange
    text = json.dumps(notice(world))
    # Act
    known = courier.read_notice(json.loads(text), world.public["sender"])
    # Assert
    assert (
        world.sealed.key.hex() in text,
        list(known.pieces) == sorted(known.pieces),
        known.wanted() == world.sealed.wanted(),
        any(name in text for name in world.sealed.side),
    ) == (False, True, False, False)


@pytest.mark.parametrize(
    "change",
    [
        lambda n: n["pieces"].update({"0" * 64: "0" * 64}),
        lambda n: n.update(chunk=2048),
        lambda n: n.update(signature="00"),
        lambda n: n.pop("pieces"),
        lambda n: n.update(more=1),
    ],
)
def test_a_changed_notice_is_refused(world, change):
    # Arrange
    changed = notice(world)
    change(changed)
    # Act
    why = world.untrusted(lambda: courier.read_notice(changed, world.public["sender"]))
    # Assert
    assert why


def test_a_notice_over_the_limits_of_the_receiver_is_refused(world):
    # Arrange
    signed = notice(world)
    # Act
    why = world.untrusted(lambda: courier.read_notice(signed, world.public["sender"], max_pieces=3))
    # Assert
    assert "limits" in why


def test_a_request_cannot_be_passed_off_as_a_notice(world):
    # Arrange
    signed = courier.request_key(world.sealed.file_id, "sender", world.folder / "sender")
    # Act
    why = world.untrusted(lambda: courier.read_notice(signed, world.public["sender"]))
    # Assert
    assert why
