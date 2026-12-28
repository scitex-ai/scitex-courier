"""Fetch the pieces of a delivery from several relays over HTTP.

A relay needs nothing but a web server that gives out its folder of pieces: ``<source>/<name of the piece>``.
No relay is trusted: a piece is saved only after it has opened with the key of the delivery.
"""

from __future__ import annotations

import http.client
import os
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from ._fragments import STAGING, TAG, Incomplete, _read

_BLOCK = 16 * 1024
_REST = 30  # seconds: the longest rest before a relay that had nothing new is asked again
_SLOWEST = 16 * 1024  # bytes per second: what arrives at least this fast is not given up in the middle of a piece
_DAY = 86400.0  # seconds: no single wait is longer, or a clock of the system could overflow


class _Pace:
    """One speed limit for all connections together."""

    def __init__(self, limit):
        self._limit, self._free, self._lock = limit, 0.0, threading.Lock()

    def take(self, count, over):
        """Wait until ``count`` more bytes are allowed, or until ``over`` is set."""
        if self._limit:
            with self._lock:
                # up to 50 ms late are made up for: a sleep is never exact
                self._free = max(self._free, time.monotonic() - 0.05) + count / self._limit
                rest = self._free - time.monotonic()
            if rest > 0:
                over.wait(min(rest, _DAY))


class _Relay:
    """One relay and the open connection to it. Redirects are not followed and no proxy is used."""

    def __init__(self, source, timeout):
        parts = urlsplit(source)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(f"{source!r}: give an address like http://relay:8000/pieces")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("an address of a relay has no user, password, query or fragment")
        kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        self.line = kind(parts.hostname, parts.port, timeout=timeout)
        self.folder = parts.path.rstrip("/")

    def close(self):
        self.line.close()

    def get(self, name, size, read):
        """The piece, or None if this relay does not have it in the right size. OSError: the line is broken."""
        used = self.line.sock is not None
        try:
            answer = self._ask(name)
        except (OSError, http.client.HTTPException):
            if not used:
                raise
            answer = self._ask(name)  # the relay had closed the idle connection: that says nothing about it
        if answer.status == 200 and answer.length in (None, size):
            data = read(answer, size + 1)
            if answer.isclosed():
                return data if len(data) == size else None
        elif answer.length is not None and answer.length <= _BLOCK:
            answer.read()  # a short "not found": the connection can be used again
            return None
        self.close()
        return None

    def _ask(self, name):
        try:
            self.line.request("GET", f"{self.folder}/{name}")
            return self.line.getresponse()
        except BaseException:
            self.close()
            raise


class _Round:
    """What all workers share. Everything here is read and changed under ``self.changed``."""

    def __init__(self, left, sources, timeout, size):
        self.left = left  # name -> check, for the pieces that are still to come
        self.order = sorted(left)  # the order of the names says nothing about the order in the file
        self.changed = threading.Condition()
        self.over = threading.Event()
        self.timeout = timeout
        self.flying = {}  # name -> when it was asked for
        self.passes = dict.fromkeys(sources, 0)  # how often a relay was asked for everything
        self.counts = dict.fromkeys(sources, 0)
        self.damaged = set()
        self.news = time.monotonic()
        # bytes that may put off the end before the next whole piece: a relay that sends only rubbish runs out of it
        self.most_credit = self.credit = 3 * size * len(sources)
        self.fault = None  # a fault on this side, such as a full disk

    def arrived(self, count):
        """Bytes of a piece that is not whole yet: a slow line is no reason to give up, a dripping one is."""
        with self.changed:
            count = min(count, self.credit)
            self.credit -= count
            self.news = min(time.monotonic(), self.news + count / _SLOWEST)

    def one_pass(self):
        """The pieces that one worker asks its relay for, each once.

        First the pieces that nobody is asking for. Then those that another relay failed to bring, or has
        been sending for longer than the timeout, so that one slow relay cannot hold up the end.
        """
        later = []
        for name in self.order:
            with self.changed:
                if self.over.is_set():
                    return
                if name not in self.left:
                    continue
                if name in self.flying:
                    later.append(name)
                    continue
                self.flying[name] = time.monotonic()
            yield name
        while True:
            with self.changed:
                later = [name for name in later if name in self.left]
                if self.over.is_set() or not later:
                    return
                now = time.monotonic()
                rest = {name: self.flying[name] + self.timeout - now if name in self.flying else 0 for name in later}
                name = min(rest, key=rest.get)
                if rest[name] > 0:
                    self.changed.wait(min(rest[name], _DAY))
                    continue
                self.flying[name] = now
                later.remove(name)
            yield name


def fetch(delivery, sources, relay, *, side=False, limit=None, wait=60, timeout=20, progress=None):
    """Bring the pieces of ``delivery`` from the relays into the folder ``relay``; then call ``restore``.

    ``delivery`` can also be a Notice: then the pieces are fetched and checked before the device has the key.
    ``sources`` are the addresses of the relays; all of them are asked at the same time. Pieces that are
    already in the folder are checked and kept, so that calling again goes on where it stopped.

    ``side``: fetch the pieces of the separate path instead, from addresses on that path.
    ``limit`` is the highest speed of all relays together in bytes per second. ``timeout``: a relay that is
    silent for so many seconds counts as broken for the moment. ``wait``: give up when no whole piece has
    arrived for so many seconds; with 0 every relay is asked once. Until every relay has been asked for
    everything it is at least three timeouts, and with ``limit`` it is longer by the time that a piece from
    each relay needs. While a piece arrives with 16 KiB per second or more, the time does not run, but for
    no more than the bytes of three pieces from each relay without a good one. On a slower line take a longer
    ``wait``, or smaller pieces.
    ``progress(there, all)`` is called when pieces have arrived.

    Returns how many pieces came from each relay. Raises Incomplete with the pieces that no relay had
    (missing) or that arrived only in a changed form (damaged); what has arrived stays in the folder.
    """
    sources = list(dict.fromkeys(sources))
    if not sources:
        raise ValueError("no relay to ask")
    if (limit is not None and limit <= 0) or not wait >= 0 or not timeout > 0:
        raise ValueError("limit and timeout must be above 0, and wait not below 0")
    relays = {source: _Relay(source, timeout) for source in sources}
    delivery._in_time()
    relay, size, checks = Path(relay), delivery.chunk + TAG, delivery._checks(side)
    relay.mkdir(parents=True, exist_ok=True)

    def there(name):
        try:
            data = _read(relay / name, size)
        except FileNotFoundError:
            return False
        return data is not None and checks[name](data)

    names = list(checks)
    left = {name: check for name, check in checks.items() if not there(name)}
    shared, pace = _Round(left, sources, timeout, size), _Pace(limit)

    def work(source):
        rest = 1
        while not shared.over.is_set():
            new = _one_pass(shared, relays[source], source, pace, size, relay)
            with shared.changed:
                shared.passes[source] += 1
                shared.changed.notify_all()
            rest = 1 if new else min(2 * rest, _REST)
            shared.over.wait(rest)
        relays[source].close()

    def guarded(source):
        try:
            work(source)
        except BaseException as error:
            with shared.changed:
                shared.fault = shared.fault or error
                shared.changed.notify_all()

    if progress:
        progress(len(names) - len(left), len(names))
    if left:
        for source in sources:
            # daemon: a relay that never ends its answer must not keep the program from ending
            threading.Thread(target=guarded, args=(source,), daemon=True).start()
    try:
        slow = size * len(sources) / limit if limit else 0
        _watch(shared, wait and wait + slow, max(wait, 3 * timeout) + slow, len(names), progress)
    finally:
        shared.over.set()
        with shared.changed:
            shared.changed.notify_all()
    with shared.changed:
        if shared.fault:
            raise shared.fault
        if left:
            missing = [name for name in names if name in left and name not in shared.damaged]
            raise Incomplete(missing, [name for name in names if name in left and name in shared.damaged])
        return dict(shared.counts)


def _watch(shared, wait, first, total, progress):
    """Report the progress until every piece is there or nothing has arrived for ``wait`` seconds.

    ``first`` holds instead of ``wait`` until every relay was asked for everything: a relay that sends a byte
    now and then never comes to an end.
    """
    told = len(shared.left)
    while True:
        with shared.changed:
            now = len(shared.left)
            if now == told:
                asked = all(shared.passes.values())
                rest = shared.news + (wait if asked else first) - time.monotonic()
                if not now or shared.fault or rest <= 0:
                    return
                shared.changed.wait(min(rest, _DAY))
                now = len(shared.left)
        if now != told and progress:
            progress(total - now, total)
        told = now


def _one_pass(shared, line, source, pace, size, folder):
    """Ask one relay for every piece that is still to come. True if it had at least one."""
    new = False
    for name in shared.one_pass():
        check = shared.left.get(name)

        def read(answer, most, name=name):
            data = bytearray()
            while len(data) < most and name in shared.left and not shared.over.is_set():
                block = answer.read1(min(_BLOCK, most - len(data)))
                if not block:
                    break
                pace.take(len(block), shared.over)
                shared.arrived(len(block))
                data += block
            return bytes(data)

        data, broken = None, False
        try:
            data = line.get(name, size, read)
        except (OSError, http.client.HTTPException):
            broken = True
        good = data is not None and check is not None and check(data)
        if good:
            _save(folder, name, data)  # before it counts as there
        with shared.changed:
            shared.flying.pop(name, None)
            if good and shared.left.pop(name, None) is not None:
                shared.counts[source] += 1
                shared.news, shared.credit, new = time.monotonic(), shared.most_credit, True
            elif data is not None and not good:
                shared.damaged.add(name)
            shared.changed.notify_all()
        if broken:
            break
    return new


def _save(folder, name, data):
    """The whole piece or nothing. After a power loss a torn piece is found by the check at the next start."""
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=STAGING)
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(data)
        os.replace(temporary, folder / name)
    except BaseException:
        os.unlink(temporary)
        raise
