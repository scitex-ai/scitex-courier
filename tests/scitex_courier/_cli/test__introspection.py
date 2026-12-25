"""The commands every SciTeX package has."""

import json

import pytest

import scitex_courier as courier


@pytest.mark.parametrize("command", [["list-python-apis"], ["dev", "list-python-apis"]])
def test_the_public_names_are_listed(run, command):
    # Arrange
    names = courier.__all__
    # Act
    done = run(*command, "--json")
    # Assert
    assert [entry["name"] for entry in json.loads(done.stdout)] == names


def test_more_words_show_signatures_and_text(run):
    # Arrange
    wanted = "seal(source, relay, side, *"
    # Act
    done = run("list-python-apis", "-vv")
    # Assert
    assert wanted in done.stdout


def test_the_list_of_mcp_tools_is_empty(run):
    # Arrange
    command = ("mcp", "list-tools", "--json")
    # Act
    done = run(*command)
    # Assert
    assert json.loads(done.stdout) == []


def test_every_listed_skill_page_can_be_read(run):
    # Arrange
    names = json.loads(run("dev", "skills", "list", "--json").stdout)
    # Act
    texts = [run("dev", "skills", "get", name).stdout for name in names]
    # Assert
    assert "SKILL.md" in names and all(text.startswith("---") for text in texts)


def test_a_path_is_not_a_skill_page(run):
    # Arrange
    name = "../../__init__.py"
    # Act
    done = run("dev", "skills", "get", name)
    # Assert
    assert done.exit_code == 2


def test_the_skill_pages_are_copied(run, tmp_path):
    # Arrange
    folder = tmp_path / "skills"
    # Act
    run("dev", "skills", "install", "--dest", folder)
    # Assert
    assert (folder / "SKILL.md").is_file()


def test_a_dry_run_copies_no_skill_page(run, tmp_path):
    # Arrange
    folder = tmp_path / "skills"
    # Act
    run("dev", "skills", "install", "--dest", folder, "--dry-run")
    # Assert
    assert not folder.exists()


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_the_completion_script_names_the_program(run, shell):
    # Arrange
    command = ("print-shell-completion", "--shell", shell)
    # Act
    done = run(*command)
    # Assert
    assert (done.exit_code, "_SCITEX_COURIER_COMPLETE" in done.stdout) == (0, True)


def test_the_whole_help_shows_every_command(run):
    # Arrange
    commands = ("create-device", "seal-file", "list-pieces", "restore-file", "skills get", "mcp list-tools")
    # Act
    done = run("--help-recursive")
    # Assert
    assert all(f"{command} [OPTIONS]" in done.stdout for command in commands)


def test_the_commands_are_listed_as_json(run):
    # Arrange
    wanted = {"create-device", "seal-file", "list-pieces", "restore-file"}
    # Act
    done = run("--json")
    # Assert
    assert wanted <= json.loads(done.stdout)["commands"].keys()


def test_without_a_command_the_help_is_shown(run):
    # Arrange
    wanted = "prototype"
    # Act
    done = run()
    # Assert
    assert (done.exit_code, wanted in done.stdout) == (0, True)
