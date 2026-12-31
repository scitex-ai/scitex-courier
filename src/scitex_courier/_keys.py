"""The signed message that gives one device the key of one file."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from ._fragments import MOST_CHUNK, MOST_PIECES, Delivery, Untrusted
from ._locks import KeyFile, lock, unlock

_SHA = hashes.SHA256()
_PSS = padding.PSS(padding.MGF1(_SHA), 32)
_BITS = 3072  # the RSA keys we make, and the shortest we accept from the other side
_FIELDS = {"file", "device", "sender", "created", "chunk", "relayed", "side", "config", "key"}


def _pem(public):
    return public.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def _fingerprint(public):
    data = public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(data).hexdigest()


def _oaep(file_id, device, sender):
    """The encrypted key opens only for this file, this device and this sender."""
    return padding.OAEP(padding.MGF1(_SHA), _SHA, f"scitex-courier/v1/{file_id}/{sender}/{device}".encode())


def _signed(purpose, body):
    """What is signed. The purpose keeps one kind of statement from being passed off as another."""
    words = f"scitex-courier/v1/{purpose}\n"
    return words.encode() + json.dumps(body, sort_keys=True, ensure_ascii=True).encode()


def _sign(private, purpose, body):
    return {**body, "signature": private.sign(_signed(purpose, body), _PSS, _SHA).hex()}


def _check(public, purpose, statement, fields, optional=frozenset()):
    """The body of a signed statement with exactly these fields; raises Untrusted."""
    try:
        body = {name: value for name, value in statement.items() if name != "signature"}
        if body.keys() - optional != fields:
            raise ValueError("other fields")
        public.verify(bytes.fromhex(statement["signature"]), _signed(purpose, body), _PSS, _SHA)
    except InvalidSignature:
        raise Untrusted("the signature is wrong") from None
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise Untrusted(str(error) or type(error).__name__) from None
    return body


def create_device(path, *, passphrase=None, locks=()):
    """A new key pair: the private key in ``path`` (readable by the owner only), the public key returned as PEM.

    Without a lock, a copy of the file is as good as the file. ``locks``: ``"machine"`` (the hardware number of
    this machine) and ``"tpm"`` (its TPM; needs tpm2-tools). With ``passphrase`` or several locks, all of them
    are needed. If the machine, the TPM or the passphrase is lost, so is the key: make a new device then.
    To use a key with a passphrase, give ``KeyFile(path, passphrase)`` in place of the path.
    """
    private = rsa.generate_private_key(public_exponent=65537, key_size=_BITS)
    data = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    if locks or passphrase is not None:
        data = lock(data, locks, passphrase)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(data)
    return _pem(private.public_key())


def _private(path):
    """Our own key. A broken file is a fault on our side: ValueError, never Untrusted."""
    path, passphrase = (path.path, path.passphrase) if isinstance(path, KeyFile) else (path, None)
    data = Path(path).read_bytes()
    try:
        if data.startswith(b"{"):
            data = unlock(data, passphrase)
        key = serialization.load_pem_private_key(data, None)
    except (TypeError, ValueError, UnsupportedAlgorithm) as error:
        raise ValueError(f"cannot read the private key in {path}: {error}") from None
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError(f"the private key in {path} is not an RSA key")
    return key


def _public(pem):
    """The key of the other side: only RSA, and not a short one."""
    try:
        key = serialization.load_pem_public_key(pem)
    except UnsupportedAlgorithm as error:
        raise ValueError(str(error)) from None
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size < _BITS:
        raise ValueError(f"the public key of the other side is not an RSA key of {_BITS} bits or more")
    return key


def wrap(delivery, device, device_public, sender_private, *, expires=None):
    """The message for one device (JSON-ready). It holds the key, encrypted for that device, and is signed.

    ``expires`` (Unix time): from then on ``unwrap``, ``fetch`` and ``restore`` refuse. The device checks this
    with its own clock; it is a rule for honest devices, not a lock.
    """
    if expires is not None and (type(expires) is not int or expires <= time.time()):
        raise ValueError("expires is a whole number of seconds since 1970, in the future")
    private = _private(sender_private)
    sender = _fingerprint(private.public_key())
    public = _public(device_public)
    body = {
        "file": delivery.file_id,
        "device": device,
        "sender": sender,
        "created": int(time.time()),
        "chunk": delivery.chunk,
        "relayed": delivery.relayed,
        "side": list(delivery.side),
        "config": delivery.config,
        "key": public.encrypt(delivery.key, _oaep(delivery.file_id, device, sender)).hex(),
    }
    if expires is not None:  # only then: a version that does not know the field refuses the message
        body["expires"] = expires
    return _sign(private, "message", body)


def unwrap(message, device, device_private, sender_public, *, max_chunk=MOST_CHUNK, max_pieces=MOST_PIECES):
    """Check the message and return the delivery; raises Untrusted before anything of it is used.

    An old message stays valid for ever: remember the ``file_id`` you have accepted, or compare
    ``created``. The limits keep a sender from asking for more memory than you want to give.
    A file ``device_private`` that cannot be read as a key is a ValueError: the fault is on your side.
    """
    private = _private(device_private)
    try:
        public = _public(sender_public)
        sender = _fingerprint(public)
        body = _check(public, "message", message, _FIELDS, {"expires"})
        if (body["device"], body["sender"]) != (device, sender):
            raise ValueError("another device or sender")
        numbers = [body[n] for n in ("created", "chunk", "relayed", "expires") if n in body]
        names = [*body["side"], body["config"]]
        if not all(type(n) is int and n >= 0 for n in numbers):
            raise ValueError("wrong types")
        if not all(re.fullmatch("[0-9a-f]{64}", n) for n in names):
            raise ValueError("wrong names")
        pieces = body["relayed"] + len(body["side"])
        if not (1024 <= body["chunk"] <= max_chunk and body["side"] and pieces <= max_pieces):
            raise ValueError("over the limits of this receiver")
        if not re.fullmatch("[0-9a-f]{32}", body["file"]):
            raise ValueError("not a file id")
        key = private.decrypt(bytes.fromhex(body["key"]), _oaep(body["file"], device, sender))
        if len(key) != 32:
            raise ValueError("not a key")
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise Untrusted(str(error) or type(error).__name__) from None
    sizes = (body["chunk"], body["relayed"], tuple(body["side"]), body["config"])
    delivery = Delivery(body["file"], key, *sizes, body["created"], body.get("expires"))
    delivery._in_time()
    return delivery
