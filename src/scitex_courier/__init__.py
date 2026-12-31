"""Deliver a file through relays that must not be able to read it."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _version

from ._desk import Desk, Notice, Refused, announce, read_notice, request_key
from ._fetch import fetch
from ._fragments import Delivery, Expired, Incomplete, Untrusted, restore, seal
from ._inbox import Inbox
from ._keys import create_device, unwrap, wrap
from ._locks import KeyFile
from ._serve import PieceServer, StatusServer
from ._trial import check_machine

try:
    __version__ = _version("scitex-courier")
except PackageNotFoundError:  # a source tree that is not installed
    __version__ = "0.0.0+local"

__all__ = [
    "Delivery",
    "Desk",
    "Expired",
    "Inbox",
    "KeyFile",
    "Incomplete",
    "Notice",
    "PieceServer",
    "Refused",
    "StatusServer",
    "Untrusted",
    "__version__",
    "announce",
    "check_machine",
    "create_device",
    "fetch",
    "read_notice",
    "request_key",
    "restore",
    "seal",
    "unwrap",
    "wrap",
]
