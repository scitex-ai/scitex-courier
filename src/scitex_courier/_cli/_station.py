"""The commands for a sender with a desk, for a receiver with an inbox, and the two web servers."""

from __future__ import annotations

import json
import math
import time
from pathlib import Path

import click

from .. import (
    Desk,
    Inbox,
    Incomplete,
    PieceServer,
    StatusServer,
    announce,
    check_machine,
    seal,
)
from .._fragments import CHUNK
from .._keys import _private
from ._main import _FILE, _PATH, _devices, _dry_run, _failures, _json, _own, _show, _yes, cli

_FOLDER = click.Path(exists=True, file_okay=False, path_type=Path)
_port = click.option("--port", type=click.IntRange(0, 65535), required=True, help="Port; 0 takes a free one.")


@cli.command("offer-file")
@click.argument("source", type=_FILE)
@click.option("--desk", type=_PATH, required=True, help="Folder of the desk, which keeps the messages back.")
@click.option("--relay", type=_PATH, required=True, help="Folder for the pieces that go through the relays.")
@click.option("--side", type=_PATH, required=True, help="Folder for the pieces that go another way.")
@click.option("--notice", type=_PATH, required=True, help="File for the notice; give it to every device.")
@click.option("--sender", type=_FILE, required=True, help="Private key file of the sender.")
@click.option(
    "--device", "devices", multiple=True, required=True, metavar="NAME=FILE", callback=_devices,
    help="A receiving device and its public key file. Repeat it for more devices.",
)  # fmt: skip
@click.option("--chunk", type=click.IntRange(min=1024), default=CHUNK, show_default=True, help="Bytes in a piece.")
@click.option("--valid-hours", type=click.FloatRange(min=0, min_open=True), help="No key is given after so many hours.")
@_dry_run
@_yes
@_json
def offer_file_command(source, desk, relay, side, notice, sender, devices, chunk, valid_hours, dry_run, yes, as_json):
    """Encrypt SOURCE into pieces and keep the messages at the desk until the devices ask.

    Until a device has asked, cancel-device still stops it. Give out the pieces and the key with serve-pieces.

    \b
    Example:
      scitex-courier offer-file movie.mp4 --desk desk --relay to-relays --side side \\
          --notice movie.notice --sender sender.pem --device a=a.pub
    """
    with _failures():
        if notice.exists() or not notice.parent.is_dir():
            raise click.UsageError("--notice needs a new file in a folder that exists")
        sender = _own(sender)
        _private(sender)
        facts = {"desk": str(desk), "relay": str(relay), "side": str(side), "notice": str(notice)}
        if dry_run:
            return _show({"dry_run": True, **facts}, as_json)
        expires = None if valid_hours is None else math.ceil(time.time() + valid_hours * 3600)
        public = {name: path.read_bytes() for name, path in devices.items()}
        delivery = seal(source, relay, side, chunk=chunk)
        written = [relay / name for name in delivery.wanted()] + [side / name for name in delivery.side]
        try:
            text = json.dumps(announce(delivery, relay, sender))
            with notice.open("x", encoding="utf-8") as f:
                written.append(notice)
                f.write(text)
            Desk(desk, sender).hold(delivery, public, expires=expires)  # last: the desk knows only what can be sent
        except BaseException:  # nobody could use the pieces
            for path in written:
                path.unlink(missing_ok=True)
            raise
        _show({"file_id": delivery.file_id, **facts, "expires": expires}, as_json)


@cli.command("cancel-device")
@click.argument("file_id")
@click.argument("device")
@click.option("--desk", type=_FOLDER, required=True, help="Folder of the desk.")
@click.option("--sender", type=_FILE, required=True, help="Private key file of the sender.")
@_dry_run
@_yes
@_json
@click.pass_context
def cancel_device_command(context, file_id, device, desk, sender, dry_run, yes, as_json):
    """Cancel DEVICE for the file FILE_ID. Exit code 5: too late, it has the key already.

    \b
    Example:
      scitex-courier cancel-device 0123456789abcdef0123456789abcdef a --desk desk --sender sender.pem
    """
    with _failures():
        place = Desk(desk, _own(sender))
        if dry_run:
            return _show({"dry_run": True, "device": device, "state": place.states(file_id).get(device)}, as_json)
        cancelled = place.cancel(file_id, device)
        _show({"file_id": file_id, "device": device, "cancelled": cancelled}, as_json)
        if not cancelled:
            click.echo("Error: too late, the device has the key already", err=True)
            context.exit(5)


@cli.command("receive-file")
@click.argument("notice", type=_FILE)
@click.option("--inbox", type=_PATH, required=True, help="Folder of the inbox of this device.")
@click.option("--device", required=True, help="Name of this device, as the sender wrote it.")
@click.option("--key", type=_FILE, required=True, help="Private key file of this device.")
@click.option("--sender", type=_FILE, required=True, help="Public key file of the sender.")
@click.option(
    "--source",
    "sources",
    multiple=True,
    required=True,
    metavar="URL",
    help="Address of the folder of pieces on a relay. Repeat it for more relays.",
)
@click.option("--desk", required=True, metavar="URL", help="Address of the sender's serve-pieces.")
@click.option("--limit", type=click.IntRange(min=1), help="Highest speed of all relays together, in bytes per second.")
@click.option(
    "--wait",
    type=click.FloatRange(min=0),
    default=60,
    show_default=True,
    help="Give up when no piece has arrived for so many seconds.",
)
@_dry_run
@_yes
@_json
@click.pass_context
def receive_file_command(
    context, notice, inbox, device, key, sender, sources, desk, limit, wait, dry_run, yes, as_json
):  # fmt: skip
    """Fetch the file of NOTICE, ask the desk for the key when all pieces are here, and restore it.

    Run it again after a break: it goes on where it stopped. Exit code 5: the desk refused.

    \b
    Example:
      scitex-courier receive-file movie.notice --inbox inbox --device a --key a.pem --sender sender.pub \\
          --source http://relay-1:8000/pieces --desk http://sender:8000
    """
    with _failures():
        if dry_run:
            return _show({"dry_run": True, "inbox": str(inbox), "desk": desk}, as_json)
        place = Inbox(inbox, device, _own(key), sender.read_bytes())
        file_id = place.take(json.loads(notice.read_bytes()))
        try:
            path = place.receive(file_id, sources, desk, limit=limit, wait=wait)
        except Incomplete as error:
            click.echo(f"Error: {error}: run the command again later", err=True)
            _show({"missing": error.missing, "damaged": error.damaged}, as_json)
            context.exit(3)
        _show({"file_id": file_id, "path": str(path)}, as_json)


@cli.command("check-machine")
@click.option("--size", type=click.IntRange(min=8), default=16, show_default=True, help="MiB of the file.")
@click.option("--folder", type=_FOLDER, help="Where to work, if not in the temporary folder of the system.")
@_json
@click.pass_context
def check_machine_command(context, size, folder, as_json):
    """Try whole deliveries on this machine, with lying relays, broken lines and other faults.

    It works in a temporary folder and with connections inside this machine only. The folder needs space for
    about four times --size. Exit code 1: a trial failed.

    \b
    Example:
      scitex-courier check-machine --size 1024 --folder /data
    """
    with _failures():
        facts = check_machine(folder, size=size)
    if as_json:
        _show(facts, as_json)
    else:
        for trial in facts["trials"]:
            click.echo(f"{'PASS' if trial['passed'] else 'FAIL'}  {trial['trial']}: {trial['result']}")
        click.echo(f"{facts['machine']}, {facts['system']}, Python {facts['python']}")
        click.echo(f"file {facts['file_mib']} MiB, highest memory use {facts['peak_memory_mib']} MiB")
    if not facts["passed"]:
        context.exit(1)


def _run(server, facts, as_json):
    """Say where the server listens, then serve until it is stopped."""
    host, port = server.server_address[:2]
    _show({"address": f"http://{f'[{host}]' if ':' in host else host}:{port}", **facts}, as_json)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


@cli.command("serve-pieces")
@_port
@click.option("--host", default="127.0.0.1", show_default=True, help="Address to listen on; 0.0.0.0 for all.")
@click.option("--relay", type=_FOLDER, help="Folder of the pieces, given out under /pieces.")
@click.option("--side", type=_FOLDER, help="Folder of the pieces of the separate path, given out under /side.")
@click.option("--desk", type=_FOLDER, help="Folder of the desk, which answers under /key. Needs --sender.")
@click.option("--sender", type=_FILE, help="Private key file of the sender.")
@_json
def serve_pieces_command(port, host, relay, side, desk, sender, as_json):
    """Give the pieces, and the key from the desk, to other machines over plain HTTP.

    A relay gives only --relay. The sender gives --side and --desk too.

    \b
    Example:
      scitex-courier serve-pieces --host 0.0.0.0 --port 8000 --relay pieces
    """
    if not (relay or side or desk) or bool(desk) != bool(sender):
        raise click.UsageError("give --relay, --side or --desk, and --sender together with --desk")
    with _failures():
        server = PieceServer(host, port, relay=relay, side=side, desk=desk and Desk(desk, _own(sender)))
        _run(server, {}, as_json)


@cli.command("serve-status")
@_port
@click.option("--inbox", type=_FOLDER, help="Folder of the inbox. Needs --device, --key and --sender.")
@click.option("--device", help="Name of this device.")
@click.option("--key", type=_FILE, help="Private key file of this device.")
@click.option("--sender", type=_FILE, help="Public key file of the sender of the inbox.")
@click.option("--desk", type=_FOLDER, help="Folder of the desk. Needs --desk-key.")
@click.option("--desk-key", type=_FILE, help="Private key file of the sender of the desk.")
@_json
def serve_status_command(port, inbox, device, key, sender, desk, desk_key, as_json):
    """Show the state of all deliveries on a web page, for this machine only.

    /status and /log give the same as JSON. The page changes nothing.

    \b
    Example:
      scitex-courier serve-status --port 8080 --inbox inbox --device a --key a.pem --sender sender.pub
    """
    if not (inbox or desk) or bool(desk) != bool(desk_key) or bool(inbox) != bool(device and key and sender):
        raise click.UsageError("give --inbox with --device, --key and --sender, or --desk with --desk-key, or both")
    with _failures():
        box = inbox and Inbox(inbox, device, _own(key), sender.read_bytes())
        _run(StatusServer(port, inbox=box, desk=desk and Desk(desk, _own(desk_key))), {}, as_json)
