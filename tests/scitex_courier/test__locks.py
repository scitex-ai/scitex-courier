"""A copied key file must be of no use without what it was locked with."""

import contextlib
import json
import os

import pytest

import scitex_courier as courier
from scitex_courier import _keys, _locks

PASSPHRASE = "correct horse battery staple"


@pytest.fixture
def number(tmp_path):
    """The hardware number of a machine, in a file that the test may change."""
    path = tmp_path / "serial-number"
    path.write_bytes(b"10000000a1b2c3d4\0")
    return path


def lock(number, locks=("machine",), passphrase=None):
    return _locks.lock(b"PRIVATE", locks, passphrase, ("/nonexistent", str(number)))


def unlock(number, content, passphrase=None):
    return _locks.unlock(content, passphrase, ("/nonexistent", str(number)))


def refused(do):
    with pytest.raises(ValueError) as error:
        do()
    return str(error.value)


@pytest.mark.parametrize("passphrase", [None, PASSPHRASE])
def test_the_same_machine_opens_what_it_locked(number, passphrase):
    # Arrange
    content = lock(number, passphrase=passphrase)
    # Act
    private = unlock(number, content, passphrase)
    # Assert
    assert private == b"PRIVATE"


def test_a_device_is_locked_to_the_machine_if_that_shows_a_number(tmp_path):
    # Arrange
    shown = any(os.access(path, os.R_OK) for path in _locks._NUMBERS)
    # Act
    with contextlib.suppress(ValueError):
        courier.create_device(tmp_path / "k", locks=["machine"])
    # Assert
    assert (tmp_path / "k").exists() == shown


def test_a_locked_key_opens_the_message(world):
    # Arrange
    public = courier.create_device(world.folder / "locked", passphrase=PASSPHRASE)
    message = courier.wrap(world.sealed, "c", public, world.folder / "sender")
    key = courier.KeyFile(world.folder / "locked", PASSPHRASE)
    # Act
    delivery = courier.unwrap(message, "c", key, world.public["sender"])
    # Assert
    assert delivery.key == world.sealed.key


def test_the_key_does_not_stand_in_the_file(number):
    # Arrange
    words = (b"PRIVATE", PASSPHRASE.encode(), b"a1b2c3d4")
    # Act
    content = lock(number, passphrase=PASSPHRASE)
    # Assert
    assert [word in content for word in words] == [False, False, False]


def test_a_copy_on_another_machine_does_not_open(number):
    # Arrange
    content = lock(number)
    number.write_bytes(b"10000000ffffeeee")
    # Act
    why = refused(lambda: unlock(number, content))
    # Assert
    assert "another machine" in why


@pytest.mark.parametrize(("given", "said"), [("wrong", "wrong passphrase"), (None, "needs its passphrase")])
def test_the_right_passphrase_is_needed(tmp_path, given, said):
    # Arrange
    courier.create_device(tmp_path / "k", passphrase=PASSPHRASE)
    # Act
    why = refused(lambda: _keys._private(courier.KeyFile(tmp_path / "k", given)))
    # Assert
    assert said in why


@pytest.mark.parametrize(
    "change",
    [
        lambda head: head.update(locks=["passphrase"]),
        lambda head: head.update(locks=[]),
        lambda head: head.update(rounds=1),
        lambda head: head.update(salt="00" * 32),
        lambda head: head.update(more=1),
    ],
)
def test_no_lock_can_be_taken_out_of_the_file(number, change):
    # Arrange
    head = json.loads(lock(number, passphrase=PASSPHRASE))
    change(head)
    # Act
    why = refused(lambda: unlock(number, json.dumps(head), PASSPHRASE))
    # Assert
    assert "does not open" in why


@pytest.mark.parametrize("content", ["{", "{}", '{"mark": "scitex-courier/v1/locked-key"}', "[]"])
def test_a_broken_file_is_a_fault_on_this_side(tmp_path, content):
    # Arrange
    (tmp_path / "k").write_text(content)
    # Act
    why = refused(lambda: _keys._private(tmp_path / "k"))
    # Assert
    assert "cannot read the private key" in why


@pytest.mark.parametrize("empty", [b"", b"\0", b"0000000000000000", b"ffffffff-ffff-ffff-ffff-ffffffffffff"])
def test_a_machine_without_a_real_number_is_refused(number, empty):
    # Arrange
    number.write_bytes(empty)
    # Act
    why = refused(lambda: lock(number))
    # Assert
    assert "no hardware number" in why


@pytest.mark.parametrize("options", [{"passphrase": ""}, {"locks": ["moon"]}, {"locks": ["passphrase"]}])
def test_a_lock_that_locks_nothing_is_refused(tmp_path, options):
    # Arrange
    path = tmp_path / "k"
    # Act
    why = refused(lambda: courier.create_device(path, **options))
    # Assert
    assert ("the locks are" in why, path.exists()) == (True, False)


def test_the_passphrase_is_not_shown_by_accident():
    # Arrange
    key = courier.KeyFile("k", PASSPHRASE)
    # Act
    shown = repr(key)
    # Assert
    assert PASSPHRASE not in shown


needs_tpm = pytest.mark.skipif(not _locks.usable_tpm(), reason="no TPM and tpm2-tools that this user may use")


@needs_tpm
def test_the_tpm_opens_what_it_locked(tmp_path):
    # Arrange
    public = courier.create_device(tmp_path / "k", locks=["tpm"])
    # Act
    private = _keys._private(tmp_path / "k")
    # Assert
    assert (private.signing.public_key(), private.encryption.public_key()) == (
        _keys._public(public).signing,
        _keys._public(public).encryption,
    )


@needs_tpm
def test_what_another_tpm_sealed_does_not_open(tmp_path):
    # Arrange
    courier.create_device(tmp_path / "k", locks=["tpm"])
    head = json.loads((tmp_path / "k").read_text())
    head["tpm"]["private"] = head["tpm"]["private"][:-8] + "00000000"  # sealed under a key that this TPM lacks
    (tmp_path / "k").write_text(json.dumps(head))
    # Act
    why = refused(lambda: _keys._private(tmp_path / "k"))
    # Assert
    assert "tpm2_load failed" in why
