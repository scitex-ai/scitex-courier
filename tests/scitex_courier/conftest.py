"""A real delivery in a temporary folder. Each test plants one fault in it or plays one attacker."""

import os
import shutil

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
