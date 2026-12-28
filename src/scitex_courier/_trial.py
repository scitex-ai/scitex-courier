"""Does everything work on this machine? Whole deliveries with planted faults, over real connections."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import resource
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

from ._desk import Desk, Refused, announce, read_notice, request_key
from ._fetch import fetch
from ._fragments import CHUNK, Untrusted, restore, seal
from ._inbox import Inbox
from ._keys import create_device, unwrap, wrap
from ._serve import PieceServer

MIB = 1024 * 1024


class _FaultyRelay(PieceServer):
    """A relay with one fault. It counts the pieces it was asked for."""

    def __init__(self, folder, fault=None):
        self.asked, self._fault = 0, fault
        super().__init__("127.0.0.1", 0, relay=folder)

    def get(self, visit):
        self.asked += 1
        if self._fault == "breaks" and self.asked % 3 == 0:  # the line is cut in the middle of a piece
            visit.send_response(200)
            visit.send_header("Content-Length", str(CHUNK + 16))
            visit.end_headers()
            visit.wfile.write(b"x" * (CHUNK // 2))
            visit.close_connection = True
            return
        super().get(_Changed(visit) if self._fault == "lies" else visit)


class _Changed:
    """Flips one bit in every answer."""

    def __init__(self, visit):
        self.path, self._visit = visit.path, visit

    def reply(self, status, content=b"", *more):
        if isinstance(content, bytes) and content:
            content = bytes([content[0] ^ 1]) + content[1:]
        self._visit.reply(status, content, *more)


@contextlib.contextmanager
def _running(*servers):
    for server in servers:
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    try:
        yield [f"http://127.0.0.1:{server.server_port}" for server in servers]
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


def _digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class _Trial:
    """One sealed file and the trials with it. Each trial returns a few words, or raises AssertionError."""

    def __init__(self, folder, size):
        self.folder, self.size = folder, size
        self.sender, self.device = folder / "sender.pem", folder / "a.pem"
        self.sender_public, self.public = create_device(self.sender), create_device(self.device)
        with open(folder / "source", "wb") as f:
            for _ in range(size):
                f.write(os.urandom(MIB))
        self.digest = _digest(folder / "source")
        self.relay, self.side = folder / "relay", folder / "side"
        self.sealed = seal(folder / "source", self.relay, self.side)
        (folder / "source").unlink()
        self.message = wrap(self.sealed, "a", self.public, self.sender)
        self.delivery = unwrap(self.message, "a", self.device, self.sender_public)

    @contextlib.contextmanager
    def _new(self, name):
        """A folder that is gone after the trial, so that a large file does not need its size many times."""
        place = self.folder / name
        place.mkdir()
        try:
            yield place
        finally:
            shutil.rmtree(place)

    def _arrives(self, relays, **options):
        with self._new("arrived") as place, _running(*relays) as addresses:
            begun = time.monotonic()
            counts = fetch(self.delivery, [a + "/pieces" for a in addresses], place / "relay", **options)
            seconds = time.monotonic() - begun
            restore(self.delivery, place / "relay", self.side, place / "target")
            assert _digest(place / "target") == self.digest, "the restored file is another one"
            return list(counts.values()), seconds

    def whole_delivery(self):
        """offer, fetch, ask for the key, restore"""
        with self._new("both") as place:
            desk = Desk(place / "desk", self.sender)
            desk.hold(self.sealed, {"a": self.public})
            inbox = Inbox(place / "inbox", "a", self.device, self.sender_public)
            file_id = inbox.take(announce(self.sealed, self.relay, self.sender))
            server = PieceServer("127.0.0.1", 0, relay=self.relay, side=self.side, desk=desk)
            begun = time.monotonic()
            with _running(server) as (address,):
                path = inbox.receive(file_id, [address + "/pieces"], address)
            seconds = time.monotonic() - begun
            assert _digest(path) == self.digest, "the restored file is another one"
            return f"{self.size / seconds:.0f} MiB/s from the notice to the file"

    def lying_relay(self):
        """one of two relays changes every piece"""
        (lies, honest), _ = self._arrives([_FaultyRelay(self.relay, "lies"), _FaultyRelay(self.relay)])
        assert lies == 0, "a changed piece was accepted"
        return f"all {honest} pieces came from the other one"

    def breaking_line(self):
        """the line is cut in every third piece"""
        relay = _FaultyRelay(self.relay, "breaks")
        (count,), _ = self._arrives([relay])
        return f"{count} pieces, asked {relay.asked} times"

    def speed_limit(self):
        """a limit for two relays together"""
        limit = max(1, self.size // 4) * MIB
        _, seconds = self._arrives([_FaultyRelay(self.relay), _FaultyRelay(self.relay)], limit=limit)
        speed = self.sealed.relayed * CHUNK / seconds
        assert speed <= limit * 1.1, f"{speed / MIB:.1f} MiB/s is over the limit of {limit // MIB}"
        return f"limit {limit // MIB} MiB/s, measured {speed / MIB:.1f}"

    def stopped_and_continued(self):
        """the fetch stops half way and is started again"""

        class Stop(Exception):
            pass

        def stop(there, pieces):
            if there >= pieces // 2:
                raise Stop

        with self._new("twice") as place:
            relay = _FaultyRelay(self.relay)
            with _running(relay) as (address,):
                with contextlib.suppress(Stop):
                    fetch(self.delivery, [address + "/pieces"], place / "relay", progress=stop)
                time.sleep(0.5)  # what is on the way may still arrive
                kept, relay.asked = len(list((place / "relay").iterdir())), 0
                fetch(self.delivery, [address + "/pieces"], place / "relay")
            restore(self.delivery, place / "relay", self.side, place / "target")
            assert _digest(place / "target") == self.digest, "the restored file is another one"
            assert relay.asked <= self.sealed.relayed - kept + 1, "pieces that were there were fetched again"
            return f"{kept} pieces kept, {relay.asked} fetched after that"

    def cancelled_device(self):
        """a device is cancelled before it asks for the key"""
        with self._new("cancel") as place:
            desk = Desk(place / "desk", self.sender)
            desk.hold(self.sealed, {"a": self.public})
            assert desk.cancel(self.sealed.file_id, "a"), "it was too late"
            try:
                desk.answer(request_key(self.sealed.file_id, "a", self.device))
            except Refused:
                return "refused"
            raise AssertionError("it got the key")

    def changed_statements(self):
        """one character is changed in the message and in the notice"""
        notice = announce(self.sealed, self.relay, self.sender)
        for statement, check in (
            (self.message, lambda s: unwrap(s, "a", self.device, self.sender_public)),
            (notice, lambda s: read_notice(s, self.sender_public)),
        ):
            wrong = json.loads(json.dumps(statement))
            wrong["file"] = ("1" if wrong["file"][0] == "0" else "0") + wrong["file"][1:]
            try:
                check(wrong)
            except Untrusted:
                continue
            raise AssertionError("it was accepted")
        return "both refused"


_TRIALS = (
    "whole_delivery", "lying_relay", "breaking_line", "speed_limit", "stopped_and_continued", "cancelled_device",
    "changed_statements",
)  # fmt: skip


def check_machine(folder=None, *, size=16):
    """Try whole deliveries with planted faults in a temporary folder (under ``folder``). Returns the facts.

    ``size``: MiB of the file. It needs about four times as much space on the disk.
    """
    if size < 8:
        raise ValueError("the file for the trials needs 8 MiB or more")
    results = []
    with tempfile.TemporaryDirectory(dir=folder, prefix="scitex-courier-check-") as place:
        trial = _Trial(Path(place), size)
        for name in _TRIALS:
            do = getattr(trial, name)
            try:
                passed, words = True, do()
            except Exception as error:  # the other trials still say something about this machine
                passed, words = False, f"{type(error).__name__}: {error}"
            results.append({"trial": do.__doc__, "passed": passed, "result": words})
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        "machine": platform.machine(),
        "system": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "file_mib": size,
        "peak_memory_mib": round(peak / (MIB if sys.platform == "darwin" else 1024)),
        "passed": all(result["passed"] for result in results),
        "trials": results,
    }
