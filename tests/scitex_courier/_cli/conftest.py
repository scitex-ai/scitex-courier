"""The command line, called in this process with real files and real keys."""

import json

import pytest
from click.testing import CliRunner

from scitex_courier._cli import main


@pytest.fixture
def run(tmp_path):
    """Call the command line; the result has exit_code, stdout and stderr."""
    return lambda *arguments: CliRunner().invoke(main, [str(a) for a in arguments])


class Desk:
    """A sender and the devices a and b that use nothing but the command line."""

    def __init__(self, folder, keys, run):
        self.run, self.folder = run, folder
        self.key = {name: private for name, (private, _) in keys.items()}
        self.public = {name: folder / f"{name}.pub" for name in keys}
        for name, (_, public) in keys.items():
            self.public[name].write_bytes(public)
        self.source, self.target = folder / "source.bin", folder / "target.bin"
        self.source.write_bytes(b"content" * 1000)
        self.relay, self.side, self.messages = folder / "relay", folder / "side", folder / "messages"

    def seal(self, *more, devices=("a",)):
        named = [part for name in devices for part in ("--device", f"{name}={self.public[name]}")]
        paths = ("--relay", self.relay, "--side", self.side, "--messages", self.messages)
        return self.run(
            "seal-file", self.source, *paths, "--sender", self.key["sender"], "--chunk", 1024, *named, *more
        )

    def receive(self, command, *more, device="a", message=None, sender="sender"):
        message = message or self.messages / f"{device}.json"
        who = ("--device", device, "--key", self.key[device], "--sender", self.public[sender])
        return self.run(command, message, *who, *more)

    def restore(self, *more, **options):
        paths = ("--relay", self.relay, "--side", self.side, "--target", self.target)
        return self.receive("restore-file", *paths, *more, **options)


@pytest.fixture
def desk(tmp_path, keys, run):
    return Desk(tmp_path, keys, run)


@pytest.fixture
def sealed(desk):
    """The desk after a file was sealed for a and b."""
    done = desk.seal("--json", devices=("a", "b"))
    assert done.exit_code == 0, done.output
    desk.facts = json.loads(done.stdout)
    return desk
