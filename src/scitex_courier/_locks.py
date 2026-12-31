"""Private keys that are of no use in a copy of the disk.

A locked key file opens only with everything it was locked with: a passphrase, the hardware number of the
machine, a TPM, or several of them together. Without a lock the keys are stored in plain text.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

LOCKS = ("machine", "passphrase", "tpm")  # in the order in which they are mixed
_ROUNDS = 600_000
_MARK = "scitex-courier/v1/locked-key"
_NUMBERS = (  # set by the maker of the hardware, not stored on the disk
    "/sys/firmware/devicetree/base/serial-number",  # Raspberry Pi and other Arm boards; readable by everybody
    "/sys/class/dmi/id/product_uuid",  # PCs; readable by root only
)


@dataclass(frozen=True)
class KeyFile:
    """A private key file with its passphrase. Use it wherever a function takes the path of a private key."""

    path: str | os.PathLike
    passphrase: str = field(repr=False)


def _machine(numbers):
    for path in numbers:
        try:
            number = Path(path).read_bytes().strip(b"\0\n ")
        except OSError:
            continue
        if len(set(number) - set(b"0fF-")) > 1:  # some makers leave it empty or fill it with zeros
            return number
    raise ValueError("this machine shows no hardware number (on a PC only root can read it)")


def _tpm(*steps, content=b""):
    """Run tools of tpm2-tools in a temporary folder; nothing is stored in the TPM."""
    if not shutil.which("tpm2_unseal"):
        raise ValueError("the lock 'tpm' needs the programs of tpm2-tools")
    with tempfile.TemporaryDirectory() as folder:

        def run(*command):
            done = subprocess.run(command, cwd=folder, input=content, capture_output=True, timeout=60)
            if done.returncode:
                raise ValueError(f"{command[0]} failed: {done.stderr.decode(errors='replace').strip()[-300:]}")
            return done.stdout

        run("tpm2_createprimary", "-Q", "-C", "o", "-g", "sha256", "-G", "ecc", "-c", "primary")
        return steps[0](run, Path(folder))


def usable_tpm():
    """Can this user work with a TPM here?"""
    try:
        return _tpm(lambda run, folder: True)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return False


def _seal_in_tpm(secret):
    def steps(run, folder):
        rules = "fixedtpm|fixedparent|noda|userwithauth"  # it cannot be moved to another TPM
        run("tpm2_create", "-Q", "-C", "primary", "-i", "-", "-u", "public", "-r", "private", "-a", rules)
        return {name: (folder / name).read_bytes().hex() for name in ("public", "private")}

    return _tpm(steps, content=secret)


def _open_with_tpm(sealed):
    def steps(run, folder):
        for name in ("public", "private"):
            (folder / name).write_bytes(bytes.fromhex(sealed[name]))
        run("tpm2_load", "-Q", "-C", "primary", "-u", "public", "-r", "private", "-c", "sealed")
        return run("tpm2_unseal", "-c", "sealed")

    return _tpm(steps)


def _cipher(parts, salt):
    """The key that encrypts the private key: from all locks together, so that every one of them is needed."""
    mixed = b"".join(len(part).to_bytes(4) + part for part in parts)
    return AESGCM(HKDF(hashes.SHA256(), 32, salt, _MARK.encode()).derive(mixed))


def _stretched(passphrase, salt, rounds):
    return PBKDF2HMAC(hashes.SHA256(), 32, salt, rounds).derive(passphrase.encode())


def lock(private, locks, passphrase, numbers=_NUMBERS):
    """``private`` (bytes) as the content of a locked key file. ``numbers``: where a machine shows its number."""
    wanted = set(locks) | ({"passphrase"} if passphrase is not None else set())
    if not wanted <= set(LOCKS) or ("passphrase" in wanted and not passphrase):
        raise ValueError(f"the locks are {', '.join(LOCKS)}; the passphrase must not be empty")
    salt, parts, head = os.urandom(32), [], {"mark": _MARK, "locks": sorted(wanted)}
    if "machine" in wanted:
        parts.append(_machine(numbers))
    if "passphrase" in wanted:
        head["rounds"] = _ROUNDS
        parts.append(_stretched(passphrase, salt, _ROUNDS))
    if "tpm" in wanted:
        secret = os.urandom(32)
        head["tpm"] = _seal_in_tpm(secret)
        parts.append(secret)
    head["salt"] = salt.hex()
    nonce, facts = os.urandom(12), json.dumps(head, sort_keys=True).encode()
    head["key"] = (nonce + _cipher(parts, salt).encrypt(nonce, private, facts)).hex()
    return json.dumps(head, indent=2).encode() + b"\n"


def unlock(content, passphrase, numbers=_NUMBERS):
    """The private key (bytes) in a locked key file. Raises ValueError and says which lock is the problem."""
    head = json.loads(content)
    if type(head) is not dict or head.get("mark") != _MARK:
        raise ValueError("not a key file")
    try:
        sealed, salt, parts = bytes.fromhex(head.pop("key")), bytes.fromhex(head["salt"]), []
        locks, facts = head["locks"], json.dumps(head, sort_keys=True).encode()
        if "machine" in locks:
            parts.append(_machine(numbers))
        if "passphrase" in locks:
            if passphrase is None:
                raise ValueError("it needs its passphrase")
            if not 1 <= head["rounds"] <= 100 * _ROUNDS:
                raise ValueError("a senseless number of rounds")
            parts.append(_stretched(passphrase, salt, head["rounds"]))
        if "tpm" in locks:
            parts.append(_open_with_tpm(head["tpm"]))
        return _cipher(parts, salt).decrypt(sealed[:12], sealed[12:], facts)
    except InvalidTag:
        causes = {"machine": "another machine", "passphrase": "a wrong passphrase", "tpm": "another TPM"}
        raise ValueError(
            f"it does not open: {' or '.join(causes[name] for name in locks)}, or a changed file"
        ) from None
    except (KeyError, TypeError) as error:
        raise ValueError(f"not a key file: {error!r}") from None
