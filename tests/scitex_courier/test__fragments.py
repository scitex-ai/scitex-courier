"""Every test starts from a real delivery and plants one fault or plays one attacker."""

import dataclasses
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

import scitex_courier as courier
from scitex_courier import _fragments

CHUNK = 1024
SECRET = b"PLAINTEXT-MARKER-7f3a"
ENV = {**os.environ, "PYTHONPATH": str(Path(courier.__file__).parents[1])}


@pytest.mark.parametrize("size", [0, 1, CHUNK - 1, CHUNK, CHUNK + 1, 5 * CHUNK])
@pytest.mark.parametrize("side_pieces", [1, 2])
def test_the_file_comes_back_byte_for_byte(make_world, size, side_pieces):
    # Arrange
    world = make_world(size, side_pieces=side_pieces)
    # Act
    world.restore()
    # Assert
    assert world.target.read_bytes() == world.source.read_bytes()


# ---- what a relay sees ----
def test_a_relay_finds_neither_text_nor_name(world):
    # Arrange
    needles = (SECRET, b"secret-name", world.sealed.key)
    # Act
    seen = b"".join(p.name.encode() + p.read_bytes() for p in world.relay.iterdir())
    # Assert
    assert not any(needle in seen for needle in needles)


def test_size_and_time_do_not_tell_the_pieces_apart(world):
    # Arrange
    pieces = [p.stat() for p in world.relay.iterdir()]
    # Act
    looks = {(s.st_size, s.st_mtime_ns) for s in pieces}
    # Assert
    assert looks == {(CHUNK + 16, _fragments._PIECE_TIME * 10**9)}


def test_a_piece_can_be_added_to_a_zip_archive(world, tmp_path):
    # Arrange
    piece = next(world.relay.iterdir())
    # Act
    with zipfile.ZipFile(tmp_path / "pieces.zip", "w") as archive:
        archive.write(piece, piece.name)
        names = archive.namelist()
    # Assert
    assert names == [piece.name]


@pytest.mark.parametrize("side_pieces", [1, 2])
def test_the_receiver_knows_which_pieces_to_fetch(make_world, side_pieces):
    # Arrange
    world = make_world(side_pieces=side_pieces)
    # Act
    names = set(world.open().wanted())
    # Assert
    assert names == {p.name for p in world.relay.iterdir()}


@pytest.mark.parametrize("side", ["relay", "relay/inside", "."])
def test_the_two_paths_need_two_folders(world, side):
    # Arrange
    folder = world.folder
    # Act
    why = world.refused(ValueError, lambda: courier.seal(world.source, folder / "relay", folder / side))
    # Assert
    assert "two folders" in why


# ---- forged pieces ----
def test_a_recipient_cannot_forge_the_file_for_another(world):
    # a knows the key, writes other pieces under the same names, and b still has its real message
    # Arrange
    got, for_b = world.open(), world.wrap("b")
    cipher = _fragments._Cipher(got)
    for index, folder in [(1, world.side), *((i, world.relay) for i in range(2, got.relayed + 2))]:
        (folder / cipher.name(index)).write_bytes(cipher.close(index, b"E" * CHUNK))
    # Act
    why = world.untrusted(lambda: world.restore(world.open("b", for_b)))
    # Assert
    assert "not what the sender signed" in why


def test_a_recipient_cannot_forge_the_configuration_either(world):
    # Arrange
    got, for_b = world.open(), world.wrap("b")
    cipher = _fragments._Cipher(got)
    (world.side / cipher.name(0)).write_bytes(cipher.close(0, b"{}".ljust(CHUNK, b"\0")))
    # Act
    why = world.untrusted(lambda: world.restore(world.open("b", for_b)))
    # Assert
    assert "not the one the sender signed" in why


# ---- pieces ----
def flip(path):
    data = bytearray(path.read_bytes())
    data[5] ^= 1
    path.write_bytes(data)


def swap(one, two):
    first = one.read_bytes()
    one.write_bytes(two.read_bytes())
    two.write_bytes(first)


def instead(make):
    def fault(pieces):
        pieces[0].unlink()
        make(pieces[0])

    return fault


FAULTS = [
    (lambda p: flip(p[0]), 0, 1),
    (lambda p: swap(p[0], p[1]), 0, 2),
    (lambda p: p[0].unlink(), 1, 0),
    (lambda p: (p[0].unlink(), flip(p[1])), 1, 1),
    (instead(lambda p: p.write_bytes(b"x" * 9_000_000)), 0, 1),
    (instead(lambda p: p.write_bytes(b"")), 0, 1),
    (instead(lambda p: p.symlink_to("/dev/zero")), 0, 1),
    (instead(lambda p: p.mkdir()), 0, 1),
    (instead(os.mkfifo), 0, 1),
]


@pytest.mark.parametrize("fault, missing, damaged", FAULTS)
def test_a_fault_on_the_relay_path_is_named(world, fault, missing, damaged):
    # Arrange
    fault(sorted(world.relay.iterdir()))
    # Act
    found = world.incomplete(world.restore)
    # Assert
    assert found == (missing, damaged)


def test_a_failed_restore_leaves_an_older_file_alone(world):
    # Arrange
    world.target.parent.mkdir()
    world.target.write_bytes(b"older")
    flip(next(world.relay.iterdir()))
    # Act
    world.incomplete(world.restore)
    # Assert
    assert [(p.name, p.read_bytes()) for p in world.target.parent.iterdir()] == [("file", b"older")]


def test_every_missing_piece_is_named_at_once(world):
    # Arrange
    for path in [*world.side.iterdir(), *world.relay.iterdir()]:
        path.unlink()
    # Act
    found = world.incomplete(world.restore)
    # Assert
    assert found == (len(world.sealed.side) + world.sealed.relayed, 0)


# ---- targets, folders and configurations ----
def test_a_target_that_is_a_folder_leaves_no_plain_text_behind(world):
    # Arrange
    world.target.mkdir(parents=True)
    # Act
    world.refused(OSError, world.restore)
    # Assert
    assert [p.name for p in world.target.parent.iterdir()] == [world.target.name]


def test_a_carrier_of_the_message_cannot_confirm_a_guessed_file(world):
    # Arrange
    content = world.source.read_bytes()
    guess = {"name": world.source.name, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    # Act
    guessed = hashlib.sha256(json.dumps(guess).encode().ljust(CHUNK, b"\0")).hexdigest()
    # Assert
    assert guessed != world.sealed.config


@pytest.mark.parametrize("change", [{"size": -1}, {"sha256": "short"}, {"sha256": "z" * 64}])
def test_a_configuration_that_makes_no_sense_is_refused(make_world, change):
    # Arrange
    world = make_world(0)
    config = {"name": "x", "size": 0, "sha256": hashlib.sha256().hexdigest(), **change}
    raw = json.dumps(config).encode().ljust(CHUNK, b"\0")
    signed = dataclasses.replace(world.sealed, config=hashlib.sha256(raw).hexdigest())
    piece = next(world.side.iterdir())
    piece.write_bytes(_fragments._Cipher(signed).close(0, raw))
    # Act
    reason = world.untrusted(lambda: world.restore(signed))
    # Assert
    assert "configuration" in reason


def test_restore_validates_the_signed_names_on_the_separate_path(world):
    # Arrange
    signed = dataclasses.replace(world.sealed, side=world.sealed.side[::-1])
    # Act
    why = world.untrusted(lambda: world.restore(signed))
    # Assert
    assert "names on the separate path" in why


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write everywhere")
def test_a_side_path_that_cannot_be_written_leaves_nothing_on_the_other(world, tmp_path):
    # Arrange
    relay, closed = tmp_path / "z" / "relay", tmp_path / "closed"
    closed.mkdir()
    closed.chmod(0o500)
    # Act
    try:
        world.refused(PermissionError, lambda: courier.seal(world.source, relay, closed, chunk=CHUNK))
    finally:
        closed.chmod(0o700)
    # Assert
    assert list(relay.iterdir()) == []


# ---- crashes, full disks and power loss: real signals, real limits, real system calls ----
SEAL = """
import sys
import scitex_courier as c
c.seal(sys.argv[1], sys.argv[2], sys.argv[3], chunk=1024)
"""


@pytest.fixture
def stopped_between_renames(tmp_path):
    """A seal in its own process, stopped when some pieces are in their folder and others are not."""
    source = tmp_path / "large.bin"
    source.write_bytes(os.urandom(150 * CHUNK))
    process = None
    for attempt in range(20):
        relay, side = tmp_path / f"r{attempt}" / "relay", tmp_path / f"s{attempt}" / "side"
        process = subprocess.Popen([sys.executable, "-c", SEAL, source, relay, side], env=ENV, stderr=subprocess.PIPE)
        while process.poll() is None and not (relay.is_dir() and any(p.is_file() for p in relay.iterdir())):
            time.sleep(0.0002)
        if process.returncode is None:
            process.send_signal(signal.SIGSTOP)
            _, status = os.waitpid(process.pid, os.WUNTRACED)
            if os.WIFSTOPPED(status) and side.is_dir() and not any(p.is_file() for p in side.iterdir()):
                break
        process.kill()
        process.communicate()
    else:
        pytest.fail("no seal could be stopped between two renames")
    yield process, relay, side
    process.kill()
    process.wait()
    process.stderr.close()


def test_a_kill_while_sealing_leaves_only_whole_pieces_in_the_folders(stopped_between_renames):
    # Arrange
    process, relay, side = stopped_between_renames
    # Act
    process.kill()
    process.communicate()
    sizes = {p.stat().st_size for p in [*relay.iterdir(), *side.iterdir()] if p.is_file()}
    # Assert
    assert (process.returncode, sizes) == (-signal.SIGKILL, {CHUNK + 16})


def test_a_seal_that_fails_between_renames_takes_its_pieces_back(stopped_between_renames):
    # somebody deletes the prepared pieces of the separate path
    # Arrange
    process, relay, side = stopped_between_renames
    shutil.rmtree(next(side.glob(_fragments.STAGING + "*")))
    # Act
    process.send_signal(signal.SIGCONT)
    _, error = process.communicate()
    left = [p for folder in (relay.parent, side.parent) for p in folder.rglob("*") if p not in (relay, side)]
    # Assert
    assert (b"FileNotFoundError" in error, left) == (True, [])


def test_staging_directories_are_inside_their_destinations(stopped_between_renames):
    # Arrange
    _, relay, side = stopped_between_renames
    # Act
    parents = {stage.parent for folder in (relay, side) for stage in folder.glob(_fragments.STAGING + "*")}
    # Assert
    assert parents == {relay, side}


LIMITED = """
import resource, sys
import scitex_courier as c
source, relay, side, target, step = sys.argv[1:]
def limit(size): resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
if step == "seal": limit(512)
delivery = c.seal(source, relay, side, chunk=1024)
limit(5000)
c.restore(delivery, relay, side, target)
"""


@pytest.mark.parametrize("step, kept", [("seal", {"relay", "side"}), ("restore", {"relay", "side", "out"})])
def test_a_write_that_fails_half_way_leaves_nothing_behind(world, tmp_path, step, kept):
    # the system refuses to let a file grow, as a full disk does
    # Arrange
    root = tmp_path / "limited"
    arguments = [world.source, root / "relay", root / "side", root / "out" / "file", step]
    # Act
    done = subprocess.run([sys.executable, "-c", LIMITED, *arguments], env=ENV, capture_output=True, text=True)
    left = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_dir() or p.parent.name == "out"}
    # Assert
    assert ("File too large" in done.stderr, left) == (True, kept)


TRACED = """
import json, sys
import scitex_courier as c
seen = []
def audit(event, values):  # Python reports every rename and open; nothing is replaced
    if event == "os.rename": seen.append(["renamed into", str(values[1]).rpartition("/")[0]])
    if event == "open": seen.append(["opened", str(values[0])])
def calls(frame, event, function):
    if event == "c_call" and function.__name__ == "fsync": seen.append(["synced", ""])
source, relay, side, target = sys.argv[1:]
sys.addaudithook(audit)
sys.setprofile(calls)
c.restore(c.seal(source, relay, side, chunk=1024), relay, side, target)
sys.setprofile(None)
print(json.dumps(seen))
"""


@pytest.mark.parametrize("name", ["relay", "side", "out"])
def test_a_folder_is_synced_after_the_last_rename_into_it(world, tmp_path, name):
    # Arrange
    root = tmp_path.resolve() / "traced"
    arguments = [world.source, root / "relay", root / "side", root / "out" / "file"]
    # Act
    done = subprocess.run([sys.executable, "-c", TRACED, *arguments], env=ENV, stdout=subprocess.PIPE, check=True)
    seen = json.loads(done.stdout)
    last = max(i for i, event in enumerate(seen) if event == ["renamed into", str(root / name)])
    # Assert
    assert seen[last + 1 : last + 3] == [["opened", str(root / name)], ["synced", ""]]


def test_pieces_that_no_receiver_takes_are_not_made(world):
    # Arrange
    chunk = _fragments.MOST_CHUNK + 1
    # Act
    why = world.refused(ValueError, lambda: courier.seal(world.source, world.relay, world.side, chunk=chunk))
    # Assert
    assert "no receiver" in why


def test_more_pieces_than_a_receiver_takes_are_not_made(world):
    # Arrange
    with open(world.source, "wb") as f:
        f.truncate(1024 * _fragments.MOST_PIECES)  # takes no room on the disk
    # Act
    why = world.refused(ValueError, lambda: courier.seal(world.source, world.relay, world.side, chunk=1024))
    # Assert
    assert "make them larger" in why


def test_a_pipe_does_not_get_around_the_limit_of_pieces(world):
    # Arrange: a program of its own writes, because a pipe may hold less than all of it
    pipe = world.folder / "pipe"
    os.mkfifo(pipe)
    writer = subprocess.Popen(["sh", "-c", 'head -c 10240 /dev/zero > "$0"', pipe], stderr=subprocess.DEVNULL)
    folders = world.folder / "r", world.folder / "s"
    # Act
    why = world.refused(ValueError, lambda: courier.seal(pipe, *folders, chunk=1024, max_pieces=5))
    writer.wait()
    # Assert
    assert ("make them larger" in why, list(folders[0].iterdir())) == (True, [])
