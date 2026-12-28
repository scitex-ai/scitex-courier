"""Two small web servers: one for the other machines, one with the status for the people at this machine."""

from __future__ import annotations

import http.server
import json
import re
import socket
from pathlib import Path

from ._desk import Refused
from ._fragments import Untrusted

_PIECE = re.compile("[0-9a-f]{64}")
_MOST = 64 * 1024  # bytes: the longest request


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "scitex-courier", ""
    disable_nagle_algorithm = True
    timeout = 60  # seconds: a silent visitor does not hold a thread for ever

    def reply(self, status, content=b"", kind="application/json"):
        data = content if isinstance(content, bytes) else json.dumps(content).encode()
        self.send_response(status)
        for name, value in {"Content-Type": kind, "Content-Length": len(data), "Cache-Control": "no-store",
                            "X-Content-Type-Options": "nosniff", **self.server.headers}.items():  # fmt: skip
            self.send_header(name, str(value))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.server.get(self)

    def do_POST(self):
        self.server.post(self)

    def log_message(self, *_):
        """The desk and the inbox write their own log."""


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    headers = {}

    def __init__(self, host, port):
        self.address_family = socket.AF_INET6 if ":" in host else socket.AF_INET
        super().__init__((host, port), _Handler)

    def handle_error(self, request, client_address):
        """A visitor that goes away in the middle is no news."""

    def post(self, visit):
        visit.close_connection = True  # what was sent is not read
        visit.reply(404, {"error": "not found"})


class PieceServer(_Server):
    """For the other machines: pieces by their exact name, and the key from the desk. It never lists anything.

    ``/pieces/<name>`` gives a relay piece, ``/side/<name>`` a piece of the separate path (its name stands only
    in the message with the key), and a signed request to ``/key`` is answered by the desk. Start it with
    ``serve_forever()``. It speaks plain HTTP: put a web server with TLS before it if the line is not yours.
    """

    def __init__(self, host, port, *, relay=None, side=None, desk=None):
        self._folders = {"pieces": relay and Path(relay), "side": side and Path(side)}
        self._desk = desk
        super().__init__(host, port)

    def get(self, visit):
        kind, _, name = visit.path.strip("/").partition("/")
        folder = self._folders.get(kind)
        try:
            if not folder or not _PIECE.fullmatch(name):
                raise FileNotFoundError
            data = (folder / name).read_bytes()
        except (FileNotFoundError, IsADirectoryError):
            return visit.reply(404, {"error": "not found"})
        visit.reply(200, data, "application/octet-stream")

    def post(self, visit):
        length = visit.headers.get("Content-Length", "")
        if visit.path != "/key" or self._desk is None or not length.isdecimal() or int(length) > _MOST:
            return super().post(visit)
        try:
            request = json.loads(visit.rfile.read(int(length)))
            message = self._desk.answer(request)
        except Refused as error:
            return visit.reply(403, {"error": str(error)})
        except (Untrusted, ValueError, RecursionError):
            return visit.reply(400, {"error": "not a request of a device"})
        visit.reply(200, message)


class StatusServer(_Server):
    """For the people at this machine: a page (``/``), the same facts as JSON (``/status``) and the log (``/log``).

    It only shows, it changes nothing, and it listens on this machine alone.
    """

    headers = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
               "connect-src 'self'", "X-Frame-Options": "DENY"}  # fmt: skip

    def __init__(self, port, *, inbox=None, desk=None):
        self._inbox, self._desk = inbox, desk
        super().__init__("127.0.0.1", port)

    def get(self, visit):
        host = visit.headers.get("Host", "").rpartition(":")[0]
        if host not in ("127.0.0.1", "localhost"):  # a foreign web page must not read it under its own name
            return visit.reply(403, {"error": "only for this machine"})
        if visit.path == "/":
            return visit.reply(200, _PAGE, "text/html; charset=utf-8")
        if visit.path == "/status":
            return visit.reply(200, self.status())
        if visit.path == "/log":
            events = [event for side in (self._inbox, self._desk) if side for event in side.log.last()]
            return visit.reply(200, sorted(events, key=lambda event: event.get("at", 0))[-100:])
        visit.reply(404, {"error": "not found"})

    def status(self):
        incoming = {name: self._inbox.status(name) for name in self._inbox.files()} if self._inbox else {}
        outgoing = {name: self._desk.states(name) for name in self._desk.files()} if self._desk else {}
        return {"incoming": incoming, "outgoing": outgoing}


_PAGE = (Path(__file__).parent / "status.html").read_bytes()
