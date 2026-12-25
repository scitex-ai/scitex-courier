"""The commands every SciTeX package has: its Python API, its skill pages and shell completion."""

from __future__ import annotations

import inspect
import json
import os
import shutil
from pathlib import Path

import click
from click.shell_completion import get_completion_class

import scitex_courier

_NAME = "scitex-courier"
_SKILLS = Path(scitex_courier.__file__).parent / "_skills" / _NAME
_json = click.option("--json", "as_json", is_flag=True, help="Print JSON.")
_yes = click.option("-y", "--yes", is_flag=True, help="Accepted for scripts; no command ever asks.")
_dry_run = click.option("--dry-run", is_flag=True, help="Say what would be written, and write nothing.")
_shell = click.option("--shell", type=click.Choice(["bash", "zsh", "fish"]), default="bash", show_default=True)


def help_recursive(context, option, value):
    """Print the help of the command and of every command below it."""
    if not value or context.resilient_parsing:
        return

    def show(command, above, name):
        here = click.Context(command, parent=above, info_name=name, **command.context_settings)
        click.echo(command.get_help(here) + "\n")
        for below in getattr(command, "commands", {}).values():
            show(below, here, below.name)

    show(context.command, None, context.info_name)
    context.exit()


@click.command("list-python-apis")
@click.option("-v", "--verbose", count=True, help="-v adds signatures, -vv the first line of the text, -vvv all of it.")
@_json
def list_python_apis(verbose, as_json):
    """List the public Python API.

    \b
    Example:
      scitex-courier list-python-apis -vv
    """
    entries = []
    for name in scitex_courier.__all__:
        thing, entry = getattr(scitex_courier, name), {"name": name}
        if verbose >= 1:
            plain = not callable(thing) or (isinstance(thing, type) and issubclass(thing, Exception))
            entry["signature"] = "" if plain else str(inspect.signature(thing))
        if verbose >= 2:
            text = inspect.getdoc(thing) or "" if callable(thing) else ""
            entry["doc"] = text if verbose >= 3 else text.partition("\n")[0]
        entries.append(entry)
    if as_json:
        click.echo(json.dumps(entries, indent=2))
        return
    for entry in entries:
        click.echo(entry["name"] + entry.get("signature", ""))
        if entry.get("doc"):
            click.echo("    " + entry["doc"].replace("\n", "\n    "))


@click.group("mcp")
def mcp():
    """Tools for AI agents over MCP: this package has none."""


@mcp.command("list-tools")
@click.option("-v", "--verbose", count=True, help="Accepted; there is nothing to add.")
@_json
def list_tools(verbose, as_json):
    """List the MCP tools. The list is empty: agents use the command line.

    \b
    Example:
      scitex-courier mcp list-tools --json
    """
    if as_json:
        click.echo("[]")
    else:
        click.echo("This package has no MCP tools.", err=True)


@click.group("dev")
def dev():
    """Commands about the package itself."""


@dev.group("skills")
def skills():
    """The skill pages for AI agents that come with the package."""


@skills.command("list")
@_json
def list_skills(as_json):
    """List the skill pages.

    \b
    Example:
      scitex-courier dev skills list
    """
    names = sorted(path.name for path in _SKILLS.glob("*.md"))
    click.echo(json.dumps(names) if as_json else "\n".join(names))


@skills.command("get")
@click.argument("name")
@_json
def get_skill(name, as_json):
    """Print the skill page NAME.

    \b
    Example:
      scitex-courier dev skills get SKILL.md
    """
    if name not in {path.name for path in _SKILLS.glob("*.md")}:
        raise click.UsageError(f"no skill page {name!r}")
    text = (_SKILLS / name).read_text(encoding="utf-8")
    click.echo(json.dumps({"name": name, "text": text}) if as_json else text, nl=as_json)


@skills.command("install")
@click.option("--dest", type=click.Path(path_type=Path), help="Folder for the pages, by default that of SciTeX.")
@_dry_run
@_yes
def install_skills(dest, dry_run, yes):
    """Copy the skill pages to a folder where agents look for them.

    \b
    Example:
      scitex-courier dev skills install --dry-run
    """
    root = Path(os.environ.get("SCITEX_DIR") or Path.home() / ".scitex")
    dest = dest or root / "skills" / _NAME / "public"
    if not dry_run:
        shutil.copytree(_SKILLS, dest, dirs_exist_ok=True)
    click.echo(f"{'Would copy' if dry_run else 'Copied'} the skill pages to {dest}")


def add_introspection(cli):
    """Add the commands to the group ``cli``."""

    @cli.command("print-shell-completion")
    @_shell
    def print_shell_completion(shell):
        """Print the script for the TAB completion.

        \b
        Example:
          eval "$(scitex-courier print-shell-completion --shell bash)"
        """
        click.echo(get_completion_class(shell)(cli, {}, _NAME, "_SCITEX_COURIER_COMPLETE").source())

    @cli.command("install-shell-completion")
    @_shell
    @_dry_run
    @_yes
    def install_shell_completion(shell, dry_run, yes):
        """Install the TAB completion. Needs scitex-courier[all].

        \b
        Example:
          scitex-courier install-shell-completion --shell bash --dry-run
        """
        try:
            from scitex_dev.cli import install_completion
        except ImportError:
            raise click.ClickException(
                "this command needs scitex-dev: pip install 'scitex-courier[all]', or use print-shell-completion"
            ) from None
        for done in install_completion(cli, shell, (_NAME,), dry_run=dry_run):
            click.echo(f"{done.status}: {done.path}")

    dev.add_command(list_python_apis)
    for command in (list_python_apis, mcp, dev):
        cli.add_command(command)
