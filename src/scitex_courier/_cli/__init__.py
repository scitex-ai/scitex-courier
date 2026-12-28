"""The command line of scitex-courier."""

from __future__ import annotations

from scitex_courier._cli import _station  # noqa: F401  its commands join the others
from scitex_courier._cli._introspection import add_introspection
from scitex_courier._cli._main import cli as main

add_introspection(main)

__all__ = ["main"]
