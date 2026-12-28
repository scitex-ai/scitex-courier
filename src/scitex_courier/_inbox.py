"""The receiver's side: fetch by the notice, ask the desk for the key last, restore, and tell how far it is."""

from __future__ import annotations

import http.client
import json
import os
import re
from pathlib import Path

from ._desk import _ID, Refused, _matches, _write, read_notice, request_key
from ._fetch import _Relay, fetch
from ._fragments import TAG, Expired, Incomplete, Untrusted, restore
from ._keys import unwrap
from ._log import Log

_WORDS = re.compile("[a-zA-Z ]{1,60}")  # all that is shown of what another machine says
_MOST = 64 * 1024 * 1024  # bytes: the longest message a desk may send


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
        place, target = self._place(file_id), self._place(file_id) / "restored"
        if target.exists():
            return target
        (place / "refused").unlink(missing_ok=True)  # the desk may think otherwise now, or a clock was wrong
        try:
            if not (place / "message").exists():
                fetch(self._notice(file_id), relays, place / "relay", **options)
                self.log.write("pieces_arrived", file=file_id)
                self._ask(file_id, desk, options.get("timeout", 20))
            delivery = self._open(file_id)
            fetch(delivery, [_under(desk, "side")], place / "side", side=True, **options)
            try:
                facts = restore(delivery, place / "relay", place / "side", target)
            except Incomplete:  # a piece was lost or damaged on this disk after it had arrived
                fetch(delivery, relays, place / "relay", **options)
                facts = restore(delivery, place / "relay", place / "side", target)
        except (Incomplete, Refused, Untrusted, OSError) as error:
            self.log.write("stopped", file=file_id, why=type(error).__name__, detail=str(error)[:300])
            if isinstance(error, (Refused, Expired)):
                _write(place / "refused", str(error)[:300])
            raise
        self.log.write("restored", file=file_id, size=facts["size"], sha256=facts["sha256"])
        return target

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

    def _open(self, file_id):
        message = json.loads((self._place(file_id) / "message").read_bytes())
        delivery = unwrap(message, self._device, self._private, self._sender)
        if delivery.file_id != file_id or set(delivery.wanted()) != self._notice(file_id).pieces.keys():
            raise Untrusted("the message does not belong to the notice")
        return delivery

    def _ask(self, file_id, desk, timeout):
        status, answer = _post(_under(desk, "key"), request_key(file_id, self._device, self._private), timeout)
        if status == 403:
            why = answer.get("error") if type(answer) is dict else None
            raise Refused(why if _matches(_WORDS, why) else "refused")
        if status != 200:
            raise ConnectionError(f"the desk answered {status}")
        unwrap(answer, self._device, self._private, self._sender)  # nothing is kept before it is checked
        _write(self._place(file_id) / "message", answer)
        self.log.write("key_arrived", file=file_id)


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
    """Status and JSON answer. No redirects, no proxy, and not more than a fixed number of bytes."""
    line = _Relay(address, timeout)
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
        line.close()
