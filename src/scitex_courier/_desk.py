"""The sender's desk: it holds the messages back until a device asks, so that a device can still be cancelled.

The desk keeps no key of a file. It keeps one finished message for each device, which only that device can
open. To cancel a device is to delete its message: from then on this desk cannot give it the key any more.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from ._fragments import MOST_CHUNK, MOST_PIECES, Untrusted, _sync
from ._keys import _check, _fingerprint, _private, _public, _sign, wrap
from ._log import Log

_NAME = re.compile(r"\w[\w.-]{0,99}")
_MOST = 8 * 1024 * 1024  # bytes: the longest message that an inbox takes from a desk
_ID, _HASH = re.compile("[0-9a-f]{32}"), re.compile("[0-9a-f]{64}")


class Refused(Exception):
    """The desk does not give the key: cancelled or expired. Also: no such file or device at this desk."""


@dataclass(frozen=True)
class Notice:
    """The relay pieces of one file as the sender signed them, without any key."""

    file_id: str
    chunk: int
    pieces: dict  # name -> SHA-256 of the encrypted piece

    def wanted(self):
        """Names of the pieces to fetch from the relays."""
        return sorted(self.pieces)

    def _checks(self, side=False):
        """For each piece to fetch: is this data what the sender signed?"""
        if side:
            raise ValueError("a notice says nothing about the separate path")

        def check(digest):
            return lambda data: hashlib.sha256(data).hexdigest() == digest

        return {name: check(digest) for name, digest in self.pieces.items()}

    def _in_time(self):
        """A notice does not expire: without a key it is of no use."""


def announce(delivery, relay, sender_private):
    """The notice (JSON-ready) for the pieces in the folder ``relay``.

    With it a device can fetch and check the pieces before it has the key. It holds no key and
    nothing that a relay does not see anyway, so it may travel over the relays.
    """
    private, pieces = _private(sender_private).signing, {}
    for name in sorted(delivery.wanted()):
        with open(Path(relay) / name, "rb") as f:
            pieces[name] = hashlib.file_digest(f, "sha256").hexdigest()
    body = {"file": delivery.file_id, "chunk": delivery.chunk, "pieces": pieces}
    return _sign(private, "notice", {**body, "sender": _fingerprint(private.public_key())})


def read_notice(notice, sender_public, *, max_chunk=MOST_CHUNK, max_pieces=MOST_PIECES):
    """Check a notice and return it as Notice for ``fetch``; raises Untrusted."""
    body = _check(_public(sender_public).signing, "notice", notice, {"file", "chunk", "pieces", "sender"})
    pieces, chunk = body["pieces"], body["chunk"]
    right = type(chunk) is int and 1024 <= chunk <= max_chunk and type(pieces) is dict and len(pieces) <= max_pieces
    right = right and _matches(_ID, body["file"])
    if not right or not all(_matches(_HASH, word) for pair in pieces.items() for word in pair):
        raise Untrusted("not a notice, or over the limits of this receiver")
    return Notice(body["file"], chunk, pieces)


def request_key(file_id, device, device_private):
    """What a device sends to the desk when it wants the key (JSON-ready, signed by the device).

    Ask only when all pieces have arrived: until then the sender can still cancel this device.
    """
    return _sign(
        _private(device_private).signing, "request", {"file": file_id, "device": device, "at": int(time.time())}
    )


class Desk:
    """The messages of one sender in ``folder``. Several programs may use one folder at the same time.

    Only ``hold`` needs the private key of the sender: leave it away on the machine that answers the devices.
    """

    def __init__(self, folder, sender_private=None):
        self._folder, self._sender = Path(folder), sender_private
        self._folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.log = Log(self._folder / "log.jsonl")
        # apart and small: whoever can reach the desk could otherwise push the real events out of the log
        self._strangers = Log(self._folder / "strangers.jsonl", most=1024 * 1024)

    def hold(self, delivery, devices, *, expires=None):
        """Keep one message for each device (``devices``: name -> public key).

        ``delivery`` holds the key of the file: do not keep it, or cancelling means less.
        """
        if not devices or not all(_matches(_NAME, name) for name in devices):
            raise ValueError("at least one device; a name has letters, digits, '_', '.' and '-'")
        if len({name.casefold() for name in devices}) < len(devices):  # one file on a disk that ignores the case
            raise ValueError("two names of devices differ only in upper and lower case")
        if self._sender is None:
            raise ValueError("this desk has no private key of the sender: it cannot take a new file")
        messages = {name: wrap(delivery, name, pem, self._sender, expires=expires) for name, pem in devices.items()}
        if max(len(json.dumps(message)) for message in messages.values()) > _MOST:
            raise ValueError("too many pieces on the separate path: the message is too long for an inbox")
        states = {name: {"state": "waiting", "key": pem.decode()} for name, pem in devices.items()}
        with self._locked():
            place = self._folder / delivery.file_id
            place.mkdir(mode=0o700)
            for name, message in messages.items():
                _write(place / f"{name}.message", message)
            _write(place / "states", {"expires": expires, "devices": states})
            _sync(self._folder)
            self.log.write("held", file=delivery.file_id, devices=sorted(devices), expires=expires)

    def answer(self, request, *, skew=300):
        """The message for the device that asks.

        Raises Refused when it is cancelled or the time is over, and Untrusted when the request does not come
        from a device of the file; which of its parts was wrong is not said, so that nobody can try out names.
        ``skew``: how many seconds the clocks of the two sides may differ.
        """
        try:
            file_id, device = self._asks(request, skew)
        except (Refused, Untrusted) as error:
            self._strangers.write("not_answered", why=str(error)[:300])
            raise Untrusted("not a request of a device of this file") from None
        try:
            message = self._give(file_id, device)
        except Refused as error:
            self.log.write("key_refused", file=file_id, device=device, why=str(error))
            raise
        self.log.write("key_given", file=file_id, device=device)
        return message

    def _asks(self, request, skew):
        """The file and the device of a request that this device signed itself, not long ago."""
        try:
            file_id, device = request["file"], request["device"]
        except (KeyError, TypeError):
            raise Untrusted("not a request") from None
        if not _matches(_NAME, device):
            raise Untrusted("not a name of a device")
        devices = self._facts(file_id)[0]["devices"]
        # a name that is not there takes as long as one that is: its signature is checked with another key
        entry = devices.get(device) or next(iter(devices.values()))
        public = _public(entry["key"].encode()).signing
        body = _check(public, "request", request, {"file", "device", "at"})
        if device not in devices:
            raise Untrusted("not a device of this file")
        if type(body["at"]) is not int or abs(time.time() - body["at"]) > skew:
            raise Untrusted("the request is old, or a clock is wrong")
        return file_id, device

    def _give(self, file_id, device):
        with self._locked():
            facts, entry = self._facts(file_id, device)
            if entry["state"] == "cancelled":
                raise Refused("cancelled")
            if _late(facts):
                raise Refused("expired")
            message = json.loads((self._folder / file_id / f"{device}.message").read_bytes())
            if entry["state"] != "released":
                entry["state"] = "released"  # written down before the key leaves
                _write(self._folder / file_id / "states", facts)
            return message

    def cancel(self, file_id, device):
        """Cancel one device. True: this desk never gives it the key. False: too late, it has left already."""
        with self._locked():
            facts, entry = self._facts(file_id, device)
            if entry["state"] == "released":
                self.log.write("cancel_too_late", file=file_id, device=device)
                return False
            place = self._folder / file_id
            if entry["state"] != "cancelled":
                entry["state"] = "cancelled"
                _write(place / "states", facts)
            (place / f"{device}.message").unlink(missing_ok=True)  # again after a crash between the two steps
            _sync(place)
            self.log.write("cancelled", file=file_id, device=device)
            return True

    def states(self, file_id):
        """For each device: waiting, released, cancelled or expired."""
        with self._locked():
            facts, _ = self._facts(file_id)
        states = {name: entry["state"] for name, entry in facts["devices"].items()}
        return {name: "expired" if state == "waiting" and _late(facts) else state for name, state in states.items()}

    def files(self):
        """The numbers of all files at this desk."""
        return sorted(p.name for p in self._folder.iterdir() if _ID.fullmatch(p.name) and (p / "states").is_file())

    def _facts(self, file_id, device=None):
        facts = None
        if _matches(_ID, file_id):
            with contextlib.suppress(FileNotFoundError):
                facts = json.loads((self._folder / file_id / "states").read_bytes())
        if facts is None:
            raise Refused("no such file at this desk")
        if device is None:
            return facts, None
        if type(device) is not str or device not in facts["devices"]:
            raise Refused("not a device of this file")
        return facts, facts["devices"][device]

    @contextlib.contextmanager
    def _locked(self):
        with open(self._folder / ".lock", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield


def _late(facts):
    return facts["expires"] is not None and time.time() >= facts["expires"]


def _matches(pattern, word):
    return type(word) is str and pattern.fullmatch(word) is not None


def _write(path, content):
    """The old or the new content, also after a power loss."""
    temporary = path.with_name(path.name + ".new")
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(content, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary, path)
    _sync(path.parent)
