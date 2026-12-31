"""The message: who can open it, who can change it, and which keys are taken."""

import dataclasses
import json
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

import scitex_courier as courier
from scitex_courier import _keys


# ---- the message ----
def test_another_device_cannot_open_the_message(world):
    # Arrange
    message = world.message
    # Act
    why = world.untrusted(lambda: world.open("b", message))
    # Assert
    assert "device" in why


CHANGES = [
    ("relayed", 3),
    ("side", ["0" * 64]),
    ("file", "0" * 32),
    ("key", "00"),
    ("signature", None),
    ("signature", "00"),
    ("created", 1),
    ("chunk", 2048),
    ("config", "0" * 64),
    ("device", "b"),
    ("extra", 1),
]


@pytest.mark.parametrize("field, value", CHANGES)
def test_a_changed_message_is_refused(world, field, value):
    # Arrange
    message = {**world.message, field: value}
    # Act
    why = world.untrusted(lambda: world.open(message=message))
    # Assert
    assert why


@pytest.mark.parametrize("message", [None, [], "x", {}, {"signature": "00"}])
def test_something_else_than_a_message_is_refused(world, message):
    # Arrange
    device = world.folder / "a"
    # Act
    why = world.untrusted(lambda: courier.unwrap(message, "a", device, world.public["sender"]))
    # Assert
    assert why


def test_a_device_cannot_claim_the_file_of_another(world):
    # b takes the message for a, names itself as the sender and signs
    # Arrange
    body = {k: v for k, v in world.message.items() if k != "signature"}
    private = _keys._private(world.folder / "b").signing
    body["sender"] = _keys._fingerprint(private.public_key())
    message = _keys._sign(private, "message", body)
    # Act
    why = world.untrusted(lambda: world.open(message=message, sender="b"))
    # Assert
    assert why


HOSTILE = [
    {"relayed": 10**12},
    {"chunk": 10**12},
    {"chunk": 1},
    {"side": ()},
    {"side": ("0" * 64,)},
    {"key": b"short"},
    {"file_id": "../../etc"},
    {"config": "x"},
]


@pytest.mark.parametrize("change", HOSTILE)
def test_a_hostile_sender_is_refused_before_anything_is_read(world, change):
    # Arrange
    message = world.wrap("a", dataclasses.replace(world.sealed, **change))
    # Act
    why = world.untrusted(lambda: world.open(message=message))
    # Assert
    assert why


def test_the_time_of_the_message_is_there_to_notice_an_old_one(world):
    # Arrange
    now = time.time()
    # Act
    created = world.open().created
    # Assert
    assert abs(now - created) < 60


def test_the_key_is_not_printed(world):
    # Arrange
    delivery = world.sealed
    # Act
    shown = repr(delivery) + str(world.open())
    # Assert
    assert repr(delivery.key) not in shown


def test_a_message_survives_json(world):
    # Arrange
    text = json.dumps(world.message)
    # Act
    delivery = world.open(message=json.loads(text))
    # Assert
    assert delivery == dataclasses.replace(world.sealed, created=delivery.created)


# ---- keys ----
def test_a_private_key_is_for_its_owner_only(tmp_path):
    # Arrange
    path = tmp_path / "new"
    # Act
    courier.create_device(path)
    # Assert
    assert path.stat().st_mode & 0o777 == 0o600


def test_a_private_key_is_never_overwritten(world):
    # Arrange
    path = world.folder / "a"
    # Act
    again = pytest.raises(FileExistsError)
    # Assert
    with again:
        courier.create_device(path)


def pem(private, encryption=None):
    encryption = encryption or serialization.NoEncryption()
    return private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption)


def test_new_devices_have_distinct_rsa_keys_for_each_role(world):
    # Arrange
    public = _keys._public(world.public["a"])
    # Act
    moduli = {public.signing.public_numbers().n, public.encryption.public_numbers().n}
    # Assert
    assert len(moduli) == 2


def test_a_message_wraps_the_delivery_key_for_the_encryption_key(world):
    # Arrange
    message = world.message
    encryption_key = _keys._private(world.folder / "a").encryption
    label = _keys._oaep(message["file"], message["device"], message["sender"])
    # Act
    key = encryption_key.decrypt(bytes.fromhex(message["key"]), label)
    # Assert
    assert key == world.sealed.key


@pytest.mark.parametrize(("sender", "device"), [("legacy", "a"), ("sender", "legacy"), ("legacy", "legacy")])
def test_a_legacy_single_key_file_still_works(world, sender, device):
    # Arrange
    private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    (world.folder / "legacy").write_bytes(pem(private))
    world.public["legacy"] = _keys._pem(private.public_key())
    message = world.wrap(device, sender=sender)
    # Act
    world.restore(world.open(device, message, sender=sender))
    # Assert
    assert world.target.read_bytes() == world.source.read_bytes()


def broken(kind):
    curve = ec.generate_private_key(ec.SECP256R1())
    return {
        "empty": b"",
        "cut off": b"-----BEGIN PRIVATE KEY-----\nMIIG",
        "with a password": pem(curve, serialization.BestAvailableEncryption(b"password")),
        "of another kind": pem(curve),
    }[kind]


@pytest.mark.parametrize("kind", ["empty", "cut off", "with a password", "of another kind"])
def test_a_broken_key_file_of_our_own_is_not_blamed_on_the_sender(world, kind):
    # Arrange
    (world.folder / "a").write_bytes(broken(kind))
    # Act
    ours = pytest.raises(ValueError, match="private key in .*/a")
    # Assert
    with ours:
        world.open()


@pytest.fixture
def short(world):
    """A device with an RSA key of 2048 bits."""
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    (world.folder / "short").write_bytes(pem(private))
    world.public["short"] = _keys._pem(private.public_key())
    return "short"


def test_a_sender_with_a_short_key_is_not_trusted(world, short):
    # Arrange
    message = world.wrap("a", sender=short)
    # Act
    why = world.untrusted(lambda: world.open(message=message, sender=short))
    # Assert
    assert "3072 bits" in why


def test_nothing_is_wrapped_for_a_device_with_a_short_key(world, short):
    # Arrange
    refused = "3072 bits"
    # Act
    error = pytest.raises(ValueError, match=refused)
    # Assert
    with error:
        world.wrap(short)


def test_nothing_is_wrapped_for_a_key_that_is_not_rsa(world):
    # Arrange
    world.public["b"] = _keys._pem(ec.generate_private_key(ec.SECP256R1()).public_key())
    # Act
    error = pytest.raises(ValueError, match="not an RSA key")
    # Assert
    with error:
        world.wrap("b")
