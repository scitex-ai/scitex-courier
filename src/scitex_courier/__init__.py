"""Deliver a file through relays that must not be able to read it."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _version

from ._fetch import fetch
from ._fragments import Delivery, Incomplete, Untrusted, restore, seal
from ._keys import create_device, unwrap, wrap

try:
    __version__ = _version("scitex-courier")
except PackageNotFoundError:  # a source tree that is not installed
    __version__ = "0.0.0+local"

__all__ = [
    "Delivery",
    "Incomplete",
    "Untrusted",
    "__version__",
    "create_device",
    "fetch",
    "restore",
    "seal",
    "unwrap",
    "wrap",
]
