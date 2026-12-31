"""A real delivery in a temporary folder. Each test plants one fault in it or plays one attacker."""

import http.server
import os
import shutil
import threading
import time
from pathlib import Path

import pytest

import scitex_courier as courier

CHUNK = 1024
SECRET = b"PLAINTEXT-MARKER-7f3a"


class World:
    """One sender, the devices a and b, and a file that is sealed for a."""

    def __init__(self, folder, keys, size=10 * CHUNK + 7, **options):
        self.folder = folder
        self.source = folder / "secret-name.bin"
        self.source.write_bytes((SECRET + os.urandom(size))[:size])
        self.relay, self.side, self.target = folder / "relay", folder / "side", folder / "out" / "file"
        self.public = {}
        for name, (private, public) in keys.items():
            shutil.copy(private, folder / name)
            self.public[name] = public
        self.sealed = courier.seal(self.source, self.relay, self.side, chunk=CHUNK, **options)
        self.message = self.wrap("a")

    def wrap(self, device, delivery=None, sender="sender"):
        return courier.wrap(delivery or self.sealed, device, self.public[device], self.folder / sender)

    def open(self, device="a", message=None, sender="sender", **limits):
        return courier.unwrap(message or self.message, device, self.folder / device, self.public[sender], **limits)

    def restore(self, delivery=None):
        return courier.restore(delivery or self.open(), self.relay, self.side, self.target)

    @staticmethod
    def refused(kind, do):
        """The reason that the error ``kind`` gave for refusing ``do``."""
        with pytest.raises(kind) as error:
            do()
        return str(error.value)

    def untrusted(self, do):
        return self.refused(courier.Untrusted, do)

    @staticmethod
    def incomplete(do):
        """How many pieces ``do`` named as missing and as damaged."""
        with pytest.raises(courier.Incomplete) as error:
            do()
        return len(error.value.missing), len(error.value.damaged)


@pytest.fixture
def wait_until():
    """Let the real clock reach a moment (Unix time)."""

    def _wait(moment):
        while time.time() < moment:
            time.sleep(0.05)

    return _wait


@pytest.fixture
def broken_package(tmp_path):
    """A copy of this package with one fault put into its code: the environment for a program that uses it."""

    def _break(module, right, wrong):
        root = tmp_path / "broken"
        copy = root / "scitex_courier"
        shutil.copytree(Path(courier.__file__).parent, copy, ignore=shutil.ignore_patterns("__pycache__"))
        code = (copy / module).read_text(encoding="utf-8")
        assert code.count(right) == 1, "the line to break is not there any more"
        (copy / module).write_text(code.replace(right, wrong), encoding="utf-8")
        return {**os.environ, "PYTHONPATH": str(root)}

    return _break


@pytest.fixture(scope="session")
def keys(tmp_path_factory):
    """Real key pairs, made once because RSA keys are slow to make. Every test works on copies."""
    folder = tmp_path_factory.mktemp("keys")
    return {name: (folder / name, courier.create_device(folder / name)) for name in ("sender", "a", "b")}


@pytest.fixture
def make_world(tmp_path, keys):
    return lambda *size, **options: World(tmp_path, keys, *size, **options)


@pytest.fixture
def world(make_world):
    return make_world()


class Relay(http.server.ThreadingHTTPServer):
    """Gives out ``folder``. ``spoil`` may change an answer or send its own."""

    daemon_threads = True

    def __init__(self, folder, spoil=None):
        self.folder, self.spoil, self.asked = folder, spoil, []
        super().__init__(("127.0.0.1", 0), _Handler)
        self.url = f"http://127.0.0.1:{self.server_port}/pieces/"
        threading.Thread(target=self.serve_forever, args=(0.01,), daemon=True).start()

    def handle_error(self, *_):
        """A receiver that goes away is no news."""


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True  # or every small answer waits 40 ms

    def do_GET(self):
        name = self.path.removeprefix("/pieces/")
        self.server.asked.append(name)
        path = self.server.folder / name
        data = path.read_bytes() if path.is_file() else None
        if self.server.spoil:
            data = self.server.spoil(self, data)
        if data is not False:
            self.answer(200 if data is not None else 404, data or b"")

    def answer(self, status, data, length=None):
        self.send_response(status)
        self.send_header("Content-Length", str(len(data) if length is None else length))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        """Quiet."""


@pytest.fixture
def start():
    relays = []

    def _start(folder, spoil=None):
        relays.append(Relay(folder, spoil))
        return relays[-1]

    yield _start
    for relay in relays:
        relay.shutdown()
        relay.server_close()
