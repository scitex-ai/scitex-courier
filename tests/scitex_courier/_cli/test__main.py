"""The commands that deliver a file."""

import json
import os
import time

import pytest

from scitex_courier import _keys


def test_every_named_device_can_restore_the_file(sealed):
    # Arrange
    sealed.restore(device="a")
    first = sealed.target.read_bytes()
    # Act
    sealed.restore(device="b")
    # Assert
    assert [first, sealed.target.read_bytes()] == [sealed.source.read_bytes()] * 2


def test_restoring_shows_the_number_of_the_file(sealed):
    # Arrange
    file_id = sealed.facts["file_id"]
    # Act
    done = sealed.restore("--json")
    # Assert
    assert json.loads(done.stdout)["file_id"] == file_id


def test_a_name_from_the_sender_cannot_steer_the_terminal(desk):
    # Arrange
    desk.source = desk.source.rename(desk.folder / "red\x1b[31m.bin")
    desk.seal()
    # Act
    done = desk.restore()
    # Assert
    assert (done.exit_code, "\x1b" in done.stdout) == (0, False)


def test_the_wanted_pieces_are_listed_one_on_each_line(sealed):
    # Arrange
    there = {path.name for path in sealed.relay.iterdir()}
    # Act
    done = sealed.receive("list-pieces")
    # Assert
    assert set(done.stdout.splitlines()) == there


def test_a_missing_piece_is_named_with_an_exit_code_of_its_own(sealed):
    # Arrange
    lost = next(sealed.relay.iterdir())
    lost.unlink()
    # Act
    done = sealed.restore("--json")
    # Assert
    assert (done.exit_code, json.loads(done.stdout)) == (3, {"missing": [lost.name], "damaged": []})


@pytest.mark.parametrize("text", ["not JSON", "{}", "[" * 100_000])
def test_a_message_that_is_none_is_not_trusted(sealed, text):
    # Arrange
    message = sealed.folder / "bad.json"
    message.write_text(text)
    # Act
    done = sealed.restore(message=message)
    # Assert
    assert done.exit_code == 4


def test_a_broken_key_of_our_own_is_a_fault_on_this_side(sealed):
    # Arrange
    sealed.key["a"] = sealed.folder / "broken.pem"
    sealed.key["a"].write_text("no key")
    # Act
    done = sealed.restore()
    # Assert
    assert (done.exit_code, "private key" in done.stderr) == (1, True)


def test_a_message_that_exists_is_not_replaced(sealed):
    # Arrange
    before = (sealed.messages / "a.json").read_bytes()
    # Act
    done = sealed.seal()
    # Assert
    assert (done.exit_code, (sealed.messages / "a.json").read_bytes()) == (2, before)


@pytest.mark.parametrize("value", ["a", "../a={pub}", "={pub}", "a=/no/such/file", "a={folder}"])
def test_a_device_needs_a_plain_name_and_a_key_file(desk, value):
    # Arrange
    value = value.format(pub=desk.public["a"], folder=desk.folder)
    # Act
    done = desk.seal("--device", value, devices=())
    # Assert
    assert (done.exit_code, desk.relay.exists()) == (2, False)


def test_a_device_is_named_only_once(desk):
    # Arrange
    devices = ("a", "a")
    # Act
    done = desk.seal(devices=devices)
    # Assert
    assert (done.exit_code, "each name once" in done.stderr) == (2, True)


@pytest.mark.parametrize("broken", ["sender", "a"])
def test_a_bad_key_shows_before_any_piece_is_made(desk, broken):
    # Arrange
    bad = desk.folder / "bad"
    bad.write_text("no key")
    keys = desk.key if broken == "sender" else desk.public
    keys[broken] = bad
    # Act
    done = desk.seal()
    # Assert
    assert (done.exit_code, desk.relay.exists()) == (1, False)


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write everywhere")
def test_a_message_that_cannot_be_written_takes_the_pieces_back(desk):
    # Arrange
    desk.messages.mkdir(mode=0o500)
    # Act
    done = desk.seal()
    # Assert
    assert (done.exit_code, [*desk.relay.iterdir(), *desk.side.iterdir()]) == (1, [])


def test_a_dry_run_of_sealing_writes_nothing(desk):
    # Arrange
    before = sorted(desk.folder.iterdir())
    # Act
    desk.seal("--dry-run")
    # Assert
    assert sorted(desk.folder.iterdir()) == before


def test_a_dry_run_of_restoring_writes_nothing(sealed):
    # Arrange
    target = sealed.target
    # Act
    done = sealed.restore("--dry-run")
    # Assert
    assert (done.exit_code, target.exists()) == (0, False)


def test_new_public_keys_are_printed(run, tmp_path):
    # Arrange
    private = tmp_path / "new.pem"
    # Act
    done = run("create-device", private)
    public_keys = _keys._public(done.stdout_bytes)
    private_keys = _keys._private(private)
    # Assert
    assert public_keys.signing.public_numbers() == private_keys.signing.public_key().public_numbers()


def test_new_public_keys_go_to_a_file(run, tmp_path):
    # Arrange
    private, public = tmp_path / "new.pem", tmp_path / "new.pub"
    # Act
    run("create-device", private, "--public", public)
    public_keys = _keys._public(public.read_bytes())
    private_keys = _keys._private(private)
    # Assert
    assert public_keys.encryption.public_numbers() == private_keys.encryption.public_key().public_numbers()


@pytest.mark.parametrize("public", ["same.pem", "no/folder.pub", "old.pub"])
def test_no_key_is_made_when_the_public_file_cannot_be_new(run, tmp_path, public):
    # Arrange
    (tmp_path / "old.pub").write_text("older")
    # Act
    done = run("create-device", tmp_path / "same.pem", "--public", tmp_path / public)
    # Assert
    assert (done.exit_code, (tmp_path / "same.pem").exists()) == (2, False)


def test_a_dry_run_makes_no_key(run, tmp_path):
    # Arrange
    private = tmp_path / "new.pem"
    # Act
    run("create-device", private, "--dry-run")
    # Assert
    assert not private.exists()


def test_a_time_limit_is_in_every_message(desk):
    # Arrange
    before = time.time()
    # Act
    desk.seal("--valid-hours", 2, devices=("a", "b"))
    # Assert
    left = [json.loads(p.read_bytes())["expires"] - before for p in desk.messages.iterdir()]
    assert [7200 <= seconds < 7300 for seconds in left] == [True, True]


# ---- fetching from relays ----
def test_the_file_comes_back_after_fetching(sealed, start):
    # Arrange
    relay = start(sealed.relay)
    sealed.receive("fetch-pieces", "--source", relay.url, "--relay", sealed.folder / "arrived")
    sealed.relay = sealed.folder / "arrived"
    # Act
    sealed.restore()
    # Assert
    assert sealed.target.read_bytes() == sealed.source.read_bytes()


def test_fetching_names_what_no_relay_had(sealed, start):
    # Arrange
    lost = sorted(sealed.relay.iterdir())[2]
    lost.unlink()
    where = ("--source", start(sealed.relay).url, "--relay", sealed.folder / "arrived", "--wait", 0)
    # Act
    done = sealed.receive("fetch-pieces", *where, "--json")
    # Assert
    assert (done.exit_code, json.loads(done.stdout)) == (3, {"missing": [lost.name], "damaged": []})


def test_an_address_that_is_no_web_address_is_a_fault_on_this_side(sealed):
    # Arrange
    where = ("--source", "file:///etc", "--relay", sealed.folder / "arrived")
    # Act
    done = sealed.receive("fetch-pieces", *where)
    # Assert
    assert (done.exit_code, "address" in done.stderr) == (1, True)


def test_a_dry_run_of_fetching_asks_no_relay(sealed, start):
    # Arrange
    relay = start(sealed.relay)
    # Act
    sealed.receive("fetch-pieces", "--source", relay.url, "--relay", sealed.folder / "arrived", "--dry-run")
    # Assert
    assert (relay.asked, (sealed.folder / "arrived").exists()) == ([], False)


# ---- a private key with a passphrase ----


@pytest.fixture
def word(desk):
    """The device a gets a key with a passphrase; gives the file with the passphrase."""
    word = desk.folder / "word"
    word.write_text("correct horse\n")
    key, public = desk.folder / "locked.pem", desk.folder / "locked.pub"
    done = desk.run("--passphrase-file", word, "create-device", key, "--public", public)
    assert done.exit_code == 0, done.output
    desk.key["a"], desk.public["a"] = key, public
    desk.seal()
    return word


def restore_with(desk, *options):
    who = ("--device", "a", "--key", desk.key["a"], "--sender", desk.public["sender"])
    where = ("--relay", desk.relay, "--side", desk.side, "--target", desk.target)
    return desk.run(*options, "restore-file", desk.messages / "a.json", *who, *where)


def test_a_key_with_a_passphrase_opens_with_it(desk, word):
    # Arrange
    options = ("--passphrase-file", word)
    # Act
    done = restore_with(desk, *options)
    # Assert
    assert (done.exit_code, desk.target.read_bytes()) == (0, desk.source.read_bytes())


@pytest.mark.parametrize(("content", "code"), [(None, 1), ("wrong\n", 1), ("\n", 2), ("", 2)])
def test_a_key_with_a_passphrase_stays_shut_without_it(desk, word, content, code):
    # Arrange
    options = ("--passphrase-file", word) if content is not None else ()
    word.write_text(content or "")
    # Act
    done = restore_with(desk, *options)
    # Assert
    assert (done.exit_code, desk.target.exists()) == (code, False)


def test_a_message_over_its_time_has_the_exit_code_of_a_refusal(desk):
    # Arrange
    desk.seal("--valid-hours", 1 / 3600, devices=("b",))
    time.sleep(2)
    # Act
    done = desk.restore(device="b")
    # Assert
    assert done.exit_code == 5


def test_two_names_that_differ_only_in_case_are_refused(desk):
    # Arrange
    named = ("--device", f"a={desk.public['a']}", "--device", f"A={desk.public['b']}")
    paths = ("--relay", desk.relay, "--side", desk.side, "--messages", desk.messages)
    # Act
    done = desk.run("seal-file", desk.source, *paths, "--sender", desk.key["sender"], *named)
    # Assert
    assert (done.exit_code, desk.relay.exists()) == (2, False)
