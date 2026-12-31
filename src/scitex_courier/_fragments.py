"""A file in equal encrypted pieces: most for the relays, a few for a separate path.

A relay sees pieces of one size under names that say nothing. Name, size and hash of the
file (the configuration) and its first pieces are meant for the separate path only.
"""

from __future__ import annotations

import errno
import hashlib
import hmac
import json
import os
import re
import shutil
import stat
import struct
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

CHUNK = 1024 * 1024
TAG = 16
MOST_CHUNK, MOST_PIECES = 64 * 1024 * 1024, 1 << 20  # what a receiver takes, if it is not told otherwise
STAGING = ".scitex-courier-"  # left behind only by a kill or a power loss; safe to delete
_PIECE_TIME = 315_619_200  # 1980-01-02 UTC, within the ZIP date range even west of UTC
_HASH = re.compile("[0-9a-f]{64}")


class Untrusted(Exception):
    """Not from the expected sender, not for this device, or not what the sender signed."""


class Expired(Untrusted):
    """The sender set a time for this delivery, and by the clock of this device it is over."""


class Incomplete(Exception):
    """Pieces are missing or damaged: fetch the named ones again. The target was not touched."""

    def __init__(self, missing, damaged):
        self.missing, self.damaged = missing, damaged
        super().__init__(f"{len(missing)} pieces missing, {len(damaged)} damaged")


@dataclass(frozen=True)
class Delivery:
    """What a receiver needs. The key is left out when it is printed."""

    file_id: str
    key: bytes = field(repr=False)
    chunk: int
    relayed: int  # pieces on the relay path
    side: tuple  # names on the separate path: the configuration, then the first pieces
    config: str  # SHA-256 of the configuration, which holds the hash of the file
    created: int = 0  # Unix time in the signed message
    expires: int | None = None  # Unix time; None: never

    def wanted(self):
        """Names of the pieces to fetch from the relays."""
        first = len(self.side)
        return [_Cipher(self).name(i) for i in range(first, first + self.relayed)]

    def _checks(self, side=False):
        """For each piece of the relays, or of the separate path: does this data open with the key?"""
        cipher = _Cipher(self)

        def check(index):
            def opens(data):
                try:
                    cipher.open(index, data)
                except InvalidTag:
                    return False
                return True

            return opens

        if side:
            self._check_side(cipher)
            return {name: check(index) for index, name in enumerate(self.side)}
        first = len(self.side)
        return {cipher.name(i): check(i) for i in range(first, first + self.relayed)}

    def _check_side(self, cipher):
        if not self.side or any(name != cipher.name(i) for i, name in enumerate(self.side)):
            raise Untrusted("the names on the separate path do not match the delivery")

    def _in_time(self):
        if self.expires is not None and time.time() >= self.expires:
            raise Expired("the time that the sender set is over")


class _Cipher:
    def __init__(self, delivery):
        def derived(purpose):
            return HKDF(hashes.SHA256(), 32, None, b"scitex-courier/v1/" + purpose).derive(delivery.key)

        self._pieces, self._names, self._file = AESGCM(derived(b"pieces")), derived(b"names"), delivery.file_id.encode()

    def name(self, index):
        return hmac.new(self._names, struct.pack(">Q", index), hashlib.sha256).hexdigest()

    @staticmethod
    def _nonce(index):
        return struct.pack(">IQ", 0, index)  # the key is fresh for every file, an index never repeats

    def close(self, index, data):
        return self._pieces.encrypt(self._nonce(index), data, self._file)

    def open(self, index, data):
        return self._pieces.decrypt(self._nonce(index), data, self._file)


def _sync(folder):
    """Make the names in ``folder`` outlive a power loss; the content of the files is synced before."""
    handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(handle)
    except OSError as error:
        if error.errno != errno.EINVAL:  # some network file systems cannot sync a folder
            raise
    finally:
        os.close(handle)


def seal(source, relay, side, *, chunk=CHUNK, side_pieces=1, max_pieces=MOST_PIECES):
    """Write the pieces of ``source`` into the folders ``relay`` and ``side``. Give the result to ``wrap``.

    The pieces appear under their final names only when all are made. They are published
    in name order with the same modification time. The staging disk can retain their creation order.

    ``max_pieces``: refuse a file that needs more. A receiver takes no more than the default if it is not told
    otherwise.
    """
    if side_pieces < 1 or chunk < 1024:
        raise ValueError("at least one piece on the separate path, and 1 KiB a piece")
    if chunk > MOST_CHUNK:
        raise ValueError(f"a piece has at most {MOST_CHUNK} bytes: no receiver would take a larger one")
    source, relay, side = Path(source), Path(relay).resolve(), Path(side).resolve()
    if relay == side or relay in side.parents or side in relay.parents:
        raise ValueError("the two paths need two folders, neither inside the other")
    for folder in (relay, side):
        folder.mkdir(parents=True, exist_ok=True)
    many = f"more than {max_pieces} pieces, which no receiver would take: make them larger"
    if source.stat().st_size > chunk * (max_pieces - 1):  # one piece is the configuration
        raise ValueError(many)
    draft = Delivery(os.urandom(16).hex(), AESGCM.generate_key(256), chunk, 0, (), "")
    cipher, digest, size, count = _Cipher(draft), hashlib.sha256(), 0, 0
    staged, placed = {}, []
    try:
        for folder in (relay, side):
            staged[folder] = Path(tempfile.mkdtemp(dir=folder, prefix=STAGING))
        with source.open("rb") as f:
            while block := f.read(chunk):
                count += 1
                if count >= max_pieces:  # a pipe has no size before, and a file can grow
                    raise ValueError(many)
                size += len(block)
                digest.update(block)
                folder = side if count <= side_pieces else relay
                (staged[folder] / cipher.name(count)).write_bytes(cipher.close(count, block.ljust(chunk, b"\0")))
        config = {"name": source.name, "size": size, "sha256": digest.hexdigest()}
        config["salt"] = os.urandom(32).hex()  # its hash travels in the open: a guessed file must not match it
        config = json.dumps(config).encode()
        if len(config) > chunk:
            raise ValueError("the file name does not fit into one piece")
        config = config.ljust(chunk, b"\0")
        (staged[side] / cipher.name(0)).write_bytes(cipher.close(0, config))
        for folder, temporary in staged.items():
            for name in sorted(p.name for p in temporary.iterdir()):
                os.utime(temporary / name, (_PIECE_TIME, _PIECE_TIME))
                with open(temporary / name, "rb") as f:
                    os.fsync(f.fileno())
                os.replace(temporary / name, folder / name)
                placed.append(folder / name)
            _sync(folder)
    except BaseException:
        for path in placed:  # their key is lost: nobody could use them
            path.unlink(missing_ok=True)
        raise
    finally:
        for temporary in staged.values():
            shutil.rmtree(temporary, ignore_errors=True)
    ours = min(count, side_pieces)
    names = tuple(cipher.name(i) for i in range(ours + 1))
    return Delivery(draft.file_id, draft.key, chunk, count - ours, names, hashlib.sha256(config).hexdigest())


def _read(path, size):
    """A regular file of exactly this size, or None. Whoever filled the folder is not trusted."""
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise
    except OSError:
        return None
    facts = os.fstat(handle)
    if not stat.S_ISREG(facts.st_mode) or facts.st_size != size:
        os.close(handle)
        return None
    with os.fdopen(handle, "rb") as f:
        return f.read(size)


def restore(delivery, relay, side, target):
    """Write the file to ``target`` when every piece is there, unchanged and as signed.

    Everything is checked before the first byte is written. Raises Incomplete (fetch the named
    pieces again) or Untrusted (asking for single pieces does not help: a device that has the key can make
    pieces that open, so empty the folders and fetch everything anew from other relays; with a notice this
    cannot happen to the relay pieces). Returns name, size and hash; the name was chosen by the sender: do
    not use it as a path.
    """
    delivery._in_time()
    relay, side, target = Path(relay), Path(side), Path(target)
    cipher, last = _Cipher(delivery), len(delivery.side) - 1 + delivery.relayed
    delivery._check_side(cipher)

    def opened(index):
        path = side / delivery.side[index] if index < len(delivery.side) else relay / cipher.name(index)
        data = _read(path, delivery.chunk + TAG)
        if data is None:
            raise InvalidTag
        return cipher.open(index, data)

    missing, damaged, config, digest, left = [], [], None, hashlib.sha256(), 0
    for index in range(last + 1):
        try:
            block = opened(index)
        except (FileNotFoundError, InvalidTag) as error:
            (missing if isinstance(error, FileNotFoundError) else damaged).append(cipher.name(index))
            continue
        if index == 0:
            config = _config(block, delivery, last)
            left = config["size"]
        elif config:
            digest.update(block[:left])
            left -= len(block[:left])
    if missing or damaged:
        raise Incomplete(missing, damaged)
    if digest.hexdigest() != config["sha256"]:
        raise Untrusted("the content is not what the sender signed: empty the folders and fetch everything anew")

    target.parent.mkdir(parents=True, exist_ok=True)
    again, left = hashlib.sha256(), config["size"]
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=STAGING, delete=False) as f:
        try:
            for index in range(1, last + 1):
                block = opened(index)[:left]
                left -= len(block)
                again.update(block)
                f.write(block)
            if again.hexdigest() != config["sha256"]:
                raise Untrusted("a piece changed while the file was written")
            f.flush()
            os.fsync(f.fileno())
        except BaseException as error:
            os.unlink(f.name)
            if isinstance(error, (FileNotFoundError, InvalidTag)):
                raise Incomplete([], [cipher.name(index)]) from None
            raise
    try:
        os.replace(f.name, target)
    except BaseException:  # the plain text must not stay behind under a hidden name
        os.unlink(f.name)
        raise
    _sync(target.parent)
    return config


def _config(raw, delivery, pieces):
    """The configuration, only if it is the one the sender signed and it fits the pieces."""
    if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), delivery.config):
        raise Untrusted("the configuration is not the one the sender signed")
    try:
        config = json.loads(raw.rstrip(b"\0"))
        size = config["size"]
        right = type(size) is int and size >= 0 and type(config["name"]) is str
        right = right and type(config["sha256"]) is str and _HASH.fullmatch(config["sha256"]) is not None
        right = right and pieces == -(-size // delivery.chunk)
    except (ValueError, KeyError, TypeError, RecursionError):
        right = False
    if not right:
        raise Untrusted("the configuration does not fit the pieces")
    return config
