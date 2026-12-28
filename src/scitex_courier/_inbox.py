"""The receiver's side: fetch by the notice, ask the desk for the key last, restore, and tell how far it is."""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import re
import socket
import threading
from pathlib import Path

from ._desk import _ID, _MOST, Refused, _matches, _write, read_notice, request_key
from ._fetch import _Relay, fetch
from ._fragments import TAG, Expired, Incomplete, Untrusted, restore
from ._keys import unwrap
from ._log import Log

_WORDS = re.compile("[a-zA-Z ]{1,60}")  # all that is shown of what another machine says


class Inbox:
    """The files of one device in ``folder``, from one sender. Everything survives a restart."""

    def __init__(self, folder, device, device_private, sender_public):
        self._folder, self._device = Path(folder), device
        self._private, self._sender = device_private, sender_public
        self._folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.log = Log(self._folder / "log.jsonl")

    def take(self, notice):
        """Accept a signed notice; from now on the file is expected. Returns its number."""
        known = read_notice(notice, self._sender)
        place = self._folder / known.file_id
        if not (place / "notice").exists():
            place.mkdir(mode=0o700, exist_ok=True)
            _write(place / "notice", notice)
            self.log.write("notice_taken", file=known.file_id, pieces=len(known.pieces))
        return known.file_id

    def receive(self, file_id, relays, desk, **options):
        """Everything that is left to do for one file. Returns the path of the restored file.

        First all pieces from the ``relays`` (addresses), then the key and the first pieces from the ``desk``
        (address), then the check and the file. After an error or a restart call it again: it goes on where
        it stopped. ``options`` are those of ``fetch``. Raises Incomplete, Refused, Untrusted or OSError.
        """
        place, target, delivery = self._place(file_id), self._place(file_id) / "restored", None
        if target.exists():
            return target
        (place / "refused").unlink(missing_ok=True)  # the desk may think otherwise now, or a clock was wrong
        try:
            known = self._notice(file_id)
            delivery = self._held(known)
            if delivery is None:
                fetch(known, relays, place / "relay", **options)
                self.log.write("pieces_arrived", file=file_id)
                delivery = self._ask(known, desk, options.get("timeout", 20))
            fetch(delivery, [_under(desk, "side")], place / "side", side=True, **options)
            try:
                facts = restore(delivery, place / "relay", place / "side", target)
            except Expired:
                raise
            except (Incomplete, Untrusted):
                # a piece was lost or damaged on this disk, or somebody with the key put a wrong one there:
                # the notice says which pieces the sender signed, and only the others are fetched again
                fetch(known, relays, place / "relay", **options)
                facts = restore(delivery, place / "relay", place / "side", target)
        except Expired as error:
            self._stopped(place, error)
            raise
        except Untrusted as error:
            if delivery is not None:  # the notice vouches for the other pieces, not for these: fetch them anew
                for name in delivery.side:
                    (place / "side" / name).unlink(missing_ok=True)
            self._stopped(place, error)
            raise
        except (Incomplete, Refused, OSError) as error:
            self._stopped(place, error)
            raise
        # not its hash: the log is shown to every user of this machine, who could compare a guessed file
        self.log.write("restored", file=file_id, size=facts["size"])
        return target

    def _stopped(self, place, error):
        self.log.write("stopped", file=place.name, why=type(error).__name__, detail=str(error)[:300])
        if isinstance(error, (Refused, Expired)):
            _write(place / "refused", str(error)[:300])

    def files(self):
        """The numbers of all files that are expected or here."""
        return sorted(p.name for p in self._folder.iterdir() if _ID.fullmatch(p.name) and (p / "notice").is_file())

    def status(self, file_id):
        """How far one file is. ``state``: fetching, complete, ready, restored or refused.

        complete: every piece from the relays is here, the key is not. ready: the key is here too.
        """
        place, known = self._place(file_id), self._notice(file_id)
        there = _present(place / "relay", known.chunk + TAG) & known.pieces.keys()
        state = "complete" if len(there) == len(known.pieces) else "fetching"
        if (place / "message").exists() and state == "complete":
            state = "ready"
        if (place / "refused").exists():
            state = "refused"
        if (place / "restored").exists():
            state = "restored"
        return {"state": state, "pieces": len(known.pieces), "arrived": len(there), "piece_bytes": known.chunk}

    def _place(self, file_id):
        if not _matches(_ID, file_id) or not (self._folder / file_id / "notice").is_file():
            raise KeyError(f"no notice for {file_id!r}")
        return self._folder / file_id

    def _notice(self, file_id):
        return read_notice(json.loads((self._place(file_id) / "notice").read_bytes()), self._sender)

    def _open(self, message, known):
        if type(message) is dict and message.get("file") != known.file_id:  # first: its time limit is not ours
            raise Untrusted("the message does not belong to the notice")
        delivery = unwrap(message, self._device, self._private, self._sender)
        if set(delivery.wanted()) != known.pieces.keys():
            raise Untrusted("the message does not belong to the notice")
        return delivery

    def _held(self, known):
        """The delivery of the message that is here already; None if there is none that fits."""
        try:
            return self._open(json.loads((self._place(known.file_id) / "message").read_bytes()), known)
        except FileNotFoundError:
            return None
        except Expired:
            raise
        except Untrusted:
            return None

    def _ask(self, known, desk, timeout):
        request = request_key(known.file_id, self._device, self._private)
        status, answer = _post(_under(desk, "key"), request, timeout)
        if status == 403:
            why = answer.get("error") if type(answer) is dict else None
            raise Refused(why if _matches(_WORDS, why) else "refused")
        if status == 400:
            raise ConnectionError("the desk does not know this file for this device and key, or a clock is wrong")
        if status != 200:
            raise ConnectionError(f"the desk answered {status}")
        delivery = self._open(answer, known)  # nothing is kept before it is checked: a wrong one would stay
        _write(self._place(known.file_id) / "message", answer)
        self.log.write("key_arrived", file=known.file_id)
        return delivery


def _under(address, name):
    return f"{address.rstrip('/')}/{name}"


def _present(folder, size):
    """Names of the regular files of the right size; what is in them is checked when the file is restored."""
    try:
        with os.scandir(folder) as entries:
            return {e.name for e in entries if e.is_file(follow_symlinks=False) and e.stat().st_size == size}
    except FileNotFoundError:
        return set()


def _post(address, content, timeout):
    """Status and JSON answer. No redirects, no proxy, and a limit for the bytes and for the whole time."""
    line = _Relay(address, timeout)
    line.line.connect()
    end = threading.Timer(3 * timeout, _cut, (line.line.sock,))  # the timeout alone allows a byte now and then
    end.daemon = True
    end.start()
    try:
        line.line.request("POST", line.folder, json.dumps(content), {"Content-Type": "application/json"})
        answer = line.line.getresponse()
        data = answer.read(_MOST + 1)
        if len(data) > _MOST:
            raise ConnectionError("the answer of the desk is too long")
        return answer.status, json.loads(data)
    except (http.client.HTTPException, ValueError, RecursionError) as error:
        raise ConnectionError(f"the desk did not answer properly: {error}") from None
    finally:
        end.cancel()
        line.close()


def _cut(line):
    with contextlib.suppress(OSError):
        line.shutdown(socket.SHUT_RDWR)
