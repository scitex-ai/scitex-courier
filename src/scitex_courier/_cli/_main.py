"""The commands that deliver a file: thin wrappers over the public functions."""

from __future__ import annotations

import contextlib
import json
import math
import re
import sys
import time
from pathlib import Path

import click

from .. import Expired, Incomplete, Refused, Untrusted, __version__, create_device, fetch, restore, seal, unwrap, wrap
from .._fragments import CHUNK, MOST_CHUNK
from .._keys import _private, _public
from .._locks import KeyFile
from ._introspection import help_recursive

_FILE = click.Path(exists=True, dir_okay=False, path_type=Path)
_PATH = click.Path(path_type=Path)
_json = click.option("--json", "as_json", is_flag=True, help="Print JSON.")
_yes = click.option("-y", "--yes", is_flag=True, help="Accepted for scripts; no command ever asks.")
_dry_run = click.option("--dry-run", is_flag=True, help="Say what would be written, and write nothing.")


@contextlib.contextmanager
def _failures():
    """Exit code 5 when a desk refused or the time is over, 4 when the other side is not to be trusted, else 1."""
    try:
        yield
    except (Refused, Untrusted, OSError, ValueError) as error:
        failed = click.ClickException(str(error))
        failed.exit_code = 5 if isinstance(error, (Refused, Expired)) else 4 if isinstance(error, Untrusted) else 1
        raise failed from None


def _show(facts, as_json):
    """Names come from the other side: JSON strings keep control characters off the terminal."""
    if as_json:
        click.echo(json.dumps(facts, indent=2))
    else:
        for name, value in facts.items():
            click.echo(f"{name}: {json.dumps(value)}")


def _received(message, device, key, sender):
    try:
        body = json.loads(message.read_bytes())
    except (ValueError, RecursionError):
        raise Untrusted("the message is not JSON") from None
    return unwrap(body, device, _own(key), sender.read_bytes())


def _receiver(command):
    """What every command of a receiver needs to open a message."""
    for option in (
        click.option("--sender", type=_FILE, required=True, help="Public key file of the sender."),
        click.option("--key", type=_FILE, required=True, help="Private key file of this device."),
        click.option("--device", required=True, help="Name of this device, as the sender wrote it."),
        click.argument("message", type=_FILE),
    ):
        command = option(command)
    return command


def _passphrase(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or not lines[0]:
        raise click.UsageError(f"the first line of {path} is empty")
    return lines[0]


def _own(path):
    """Our private key file, with the passphrase if one was given."""
    passphrase = click.get_current_context().find_root().obj
    return path if passphrase is None else KeyFile(path, passphrase)


@click.group(
    invoke_without_command=True,
    context_settings={"help_option_names": ["-h", "--help"]},
    help=f"""scitex-courier (v{__version__}) — Deliver a file through relays that must not be able to read it.

    Stage: prototype. No outside person has reviewed it; do not protect real secrets with it yet.

    \b
    Example:
      scitex-courier create-device a.pem --public a.pub
      scitex-courier seal-file movie.mp4 --relay to-relays --side side \\
          --messages messages --sender sender.pem --device a=a.pub
      scitex-courier restore-file messages/a.json --device a --key a.pem \\
          --sender sender.pub --relay to-relays --side side --target movie.mp4

    There is no configuration file: every path is an argument, and nothing is read from ~/.scitex/.

    \b
    Exit codes:
      0  done
      1  a fault on this side (a file, a disk, your own key)
      2  wrong use of the command
      3  pieces are missing or damaged: fetch them again
      4  not to be trusted: fetching again does not help
      5  refused: cancelled, expired, or too late to cancel
    """,
)
@click.version_option(__version__, "-V", "--version", message="scitex-courier/%(version)s")
@click.option(
    "--help-recursive", is_flag=True, is_eager=True, expose_value=False, callback=help_recursive,
    help="Show the help of every command.",
)  # fmt: skip
@click.option("--json", "as_json", is_flag=True, help="Without a command: list the commands as JSON.")
@click.option(
    "--passphrase-file",
    type=_FILE,
    help="File whose first line is the passphrase of your private key. Give it before the command.",
)
@click.pass_context
def cli(context, as_json, passphrase_file):  # fmt: skip
    context.obj = _passphrase(passphrase_file) if passphrase_file else None
    if context.invoked_subcommand is None:
        if as_json:
            commands = {name: command.get_short_help_str(200) for name, command in cli.commands.items()}
            click.echo(json.dumps({"version": __version__, "commands": commands}, indent=2))
        else:
            click.echo(context.get_help())


@cli.command("create-device")
@click.argument("private", type=_PATH)
@click.option("--public", type=_PATH, help="File for the public keys. Without it the keys are printed.")
@click.option(
    "--lock",
    "locks",
    multiple=True,
    type=click.Choice(["machine", "tpm"]),
    help="Bind the key to this machine's hardware number or TPM. Repeat it for both.",
)
@_dry_run
@_yes
@_json
def create_device_command(private, public, locks, dry_run, yes, as_json):  # fmt: skip
    """Make signing and encryption keys for one device. Both private keys go in PRIVATE.

    An existing file is never replaced. Use --lock or --passphrase-file to encrypt the private keys.
    Opening an encrypted key file requires every lock and passphrase used to create it.

    \b
    Example:
      scitex-courier create-device a.pem --public a.pub
      scitex-courier --passphrase-file secret.txt create-device a.pem --public a.pub --lock machine
    """
    with _failures():
        if public and (public.resolve() == private.resolve() or not public.parent.is_dir()):
            raise click.UsageError("--public needs a file of its own in a folder that exists")
        for path in (private, public):
            if path and path.exists():
                raise click.UsageError(f"{path} exists")
        facts = {"private_key_file": str(private), "public_key_file": public and str(public)}
        if dry_run:
            return _show({"dry_run": True, **facts}, as_json)
        passphrase = click.get_current_context().find_root().obj
        public_keys = create_device(private, passphrase=passphrase, locks=locks)
        if public:
            with public.open("xb") as f:
                f.write(public_keys)
        if as_json:
            _show({**facts, "public_key": public_keys.decode()}, as_json)
        elif public:
            _show(facts, as_json)
        else:
            click.echo(public_keys, nl=False)


def _devices(context, option, values):
    devices = {}
    for value in values:
        name, _, path = value.partition("=")
        if not re.fullmatch(r"\w[\w.-]*", name) or name in devices or not Path(path).is_file():
            raise click.BadParameter(f"{value!r}: give NAME=FILE, each name once, with a public key file that exists")
        if name.casefold() in (known.casefold() for known in devices):  # one file on a disk that ignores the case
            raise click.BadParameter(f"{value!r}: another name differs only in upper and lower case")
        devices[name] = Path(path)
    return devices


@cli.command("seal-file")
@click.argument("source", type=_FILE)
@click.option("--relay", type=_PATH, required=True, help="Folder for the pieces that go through the relays.")
@click.option("--side", type=_PATH, required=True, help="Folder for the pieces that go another way.")
@click.option("--messages", type=_PATH, required=True, help="Folder for the messages, NAME.json for each device.")
@click.option("--sender", type=_FILE, required=True, help="Private key file of the sender.")
@click.option(
    "--device", "devices", multiple=True, required=True, metavar="NAME=FILE", callback=_devices,
    help="A receiving device and its public key file. Repeat it for more devices.",
)  # fmt: skip
@click.option(
    "--chunk", type=click.IntRange(1024, MOST_CHUNK), default=CHUNK, show_default=True, help="Bytes in a piece."
)
@click.option("--side-pieces", type=click.IntRange(min=1), default=1, show_default=True, help="Pieces for --side.")
@click.option(
    "--valid-hours",
    type=click.FloatRange(min=0, min_open=True),
    help="After so many hours the devices refuse the messages, by their own clock.",
)
@_dry_run
@_yes
@_json
def seal_file_command(
    source, relay, side, messages, sender, devices, chunk, side_pieces, valid_hours, dry_run, yes, as_json
):  # fmt: skip
    """Encrypt SOURCE into pieces and write one message for each device.

    The key exists only inside the messages: a device that is not named here cannot be added later.

    \b
    Example:
      scitex-courier seal-file movie.mp4 --relay to-relays --side side \\
          --messages messages --sender sender.pem --device a=a.pub --device b=b.pub
    """
    with _failures():
        targets = {name: messages / f"{name}.json" for name in devices}
        for target in targets.values():
            if target.exists():
                raise click.UsageError(f"{target} exists")
        sender = _own(sender)
        _private(sender)  # a bad key has to show before the pieces are made, not after
        public = {name: path.read_bytes() for name, path in devices.items()}
        for pem in public.values():
            _public(pem)
        facts = {"relay": str(relay), "side": str(side), "messages": [str(t) for t in targets.values()]}
        if dry_run:
            return _show({"dry_run": True, **facts}, as_json)
        expires = None if valid_hours is None else math.ceil(time.time() + valid_hours * 3600)
        messages.mkdir(parents=True, exist_ok=True)
        delivery = seal(source, relay, side, chunk=chunk, side_pieces=side_pieces)
        written = [relay / name for name in delivery.wanted()] + [side / name for name in delivery.side]
        try:
            for name, target in targets.items():
                message = json.dumps(wrap(delivery, name, public[name], sender, expires=expires))
                with target.open("x", encoding="utf-8") as f:
                    written.append(target)
                    f.write(message)
        except BaseException:  # without all its messages the delivery is of no use: take it back
            for path in written:
                path.unlink(missing_ok=True)
            raise
        if expires is not None:
            facts["expires"] = expires
        counts = {"relay_pieces": delivery.relayed, "side_pieces": len(delivery.side)}
        _show({"file_id": delivery.file_id, **facts, **counts}, as_json)


@cli.command("list-pieces")
@_receiver
@_json
def list_pieces_command(message, device, key, sender, as_json):
    """List the pieces that MESSAGE needs from the relays, one name on each line.

    \b
    Example:
      scitex-courier list-pieces messages/a.json --device a --key a.pem --sender sender.pub
    """
    with _failures():
        delivery = _received(message, device, key, sender)
    if as_json:
        facts = {"file_id": delivery.file_id, "created": delivery.created}
        _show({**facts, "relay": delivery.wanted(), "side": list(delivery.side)}, as_json)
    else:
        for name in delivery.wanted():
            click.echo(name)


@cli.command("fetch-pieces")
@_receiver
@click.option(
    "--source",
    "sources",
    multiple=True,
    required=True,
    metavar="URL",
    help="Address of the folder of pieces on a relay. Repeat it for more relays.",
)
@click.option("--relay", type=_PATH, required=True, help="Folder for the pieces that arrive.")
@click.option("--limit", type=click.IntRange(min=1), help="Highest speed of all relays together, in bytes per second.")
@click.option(
    "--wait",
    type=click.FloatRange(min=0),
    default=60,
    show_default=True,
    help="Give up when no whole piece has arrived for so many seconds. Take more on a line below 16 KiB per second.",
)
@click.option(
    "--timeout",
    type=click.FloatRange(min=0, min_open=True),
    default=20,
    show_default=True,
    help="Seconds of silence after which a relay counts as broken for the moment.",
)
@_dry_run
@_yes
@_json
@click.pass_context
def fetch_pieces_command(
    context, message, device, key, sender, sources, relay, limit, wait, timeout, dry_run, yes, as_json
):  # fmt: skip
    """Fetch the pieces that MESSAGE needs from the relays, all relays at the same time.

    A relay is any web server that gives out its folder of pieces. Each piece is checked before it is saved.
    Run the command again to go on after a break: what is there is checked and kept.

    \b
    Example:
      scitex-courier fetch-pieces messages/a.json --device a --key a.pem --sender sender.pub \\
          --source http://relay-1:8000/pieces --source http://relay-2:8000/pieces --relay from-relays
    """
    with _failures():
        delivery = _received(message, device, key, sender)
        facts = {"file_id": delivery.file_id, "relay": str(relay)}
        if dry_run:
            return _show({"dry_run": True, **facts, "sources": list(sources)}, as_json)

        def progress(there, pieces):
            click.echo(f"\r{there} of {pieces} pieces", nl=there == pieces, err=True)

        seen = None if as_json or not sys.stderr.isatty() else progress
        try:
            counts = fetch(delivery, sources, relay, limit=limit, wait=wait, timeout=timeout, progress=seen)
        except Incomplete as error:
            click.echo(f"Error: {error}: no relay brought them whole and in time", err=True)
            _show({"missing": error.missing, "damaged": error.damaged}, as_json)
            context.exit(3)
        _show({**facts, "pieces": delivery.relayed, "from": counts}, as_json)


@cli.command("restore-file")
@_receiver
@click.option("--relay", type=_PATH, required=True, help="Folder with the pieces from the relays.")
@click.option("--side", type=_PATH, required=True, help="Folder with the pieces that came another way.")
@click.option("--target", type=_PATH, required=True, help="File to write. An older file there is replaced.")
@_dry_run
@_yes
@_json
@click.pass_context
def restore_file_command(context, message, device, key, sender, relay, side, target, dry_run, yes, as_json):
    """Check the pieces that MESSAGE names and write the file to --target.

    Nothing is written before everything is checked. When pieces are missing or damaged (exit code 3),
    their names are printed. An old message stays valid: remember each file_id you have accepted.
    --dry-run checks the message only, not the pieces.

    \b
    Example:
      scitex-courier restore-file messages/a.json --device a --key a.pem \\
          --sender sender.pub --relay to-relays --side side --target movie.mp4
    """
    with _failures():
        delivery = _received(message, device, key, sender)
        facts = {"file_id": delivery.file_id, "created": delivery.created, "target": str(target)}
        if dry_run:
            return _show({"dry_run": True, **facts}, as_json)
        try:
            config = restore(delivery, relay, side, target)
        except Incomplete as error:
            click.echo(f"Error: {error}: fetch them again", err=True)
            _show({"missing": error.missing, "damaged": error.damaged}, as_json)
            context.exit(3)
        _show({**facts, **{name: config[name] for name in ("name", "size", "sha256")}}, as_json)
