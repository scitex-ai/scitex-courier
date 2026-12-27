"""The check that stops a wrong release tag, on real git repositories."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github" / "ci" / "check-tag.sh"


def git(folder, *words):
    who = {f"GIT_{role}_{part}": "test@example.org" for role in ("AUTHOR", "COMMITTER") for part in ("NAME", "EMAIL")}
    alone = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    done = subprocess.run(
        ["git", "-C", str(folder), *words],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, **who, **alone},
    )
    return done.stdout.strip()


def commit(folder, version):
    (folder / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{version}"\n')
    git(folder, "add", "pyproject.toml")
    git(folder, "commit", "-q", "-m", version)


@pytest.fixture
def checkout(tmp_path):
    """A clone with version 0.1.0 on main."""
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    commit(origin, "0.1.0")
    git(tmp_path, "clone", "-q", str(origin), "clone")
    return tmp_path / "clone"


def check(folder, tag):
    return subprocess.run(["bash", str(SCRIPT), tag], cwd=folder, capture_output=True, text=True)


def test_a_tag_of_the_version_on_main_is_accepted(checkout):
    # Arrange
    git(checkout, "tag", "v0.1.0")
    # Act
    done = check(checkout, "v0.1.0")
    # Assert
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_tag_with_another_version_is_refused(checkout):
    # Arrange
    git(checkout, "tag", "v0.2.0")
    # Act
    done = check(checkout, "v0.2.0")
    # Assert
    assert (done.returncode, "is not the version 0.1.0" in done.stdout) == (1, True)


def test_a_tag_whose_commit_is_not_on_main_is_refused(checkout):
    # Arrange
    git(checkout, "switch", "-q", "-c", "side")
    commit(checkout, "0.1.1")
    git(checkout, "tag", "v0.1.1")
    # Act
    done = check(checkout, "v0.1.1")
    # Assert
    assert (done.returncode, "is not on main" in done.stdout) == (1, True)


def test_a_tag_that_does_not_exist_is_refused(checkout):
    # Arrange: version 0.1.0 is there, its tag is not
    tag = "v0.1.0"
    # Act
    done = check(checkout, tag)
    # Assert
    assert (done.returncode, "there is no tag" in done.stdout) == (1, True)


def test_a_checkout_of_another_commit_is_refused(checkout):
    # Arrange
    git(checkout, "tag", "v0.1.0")
    git(checkout, "commit", "-q", "--allow-empty", "-m", "later")
    # Act
    done = check(checkout, "v0.1.0")
    # Assert
    assert (done.returncode, "the checkout is not the commit" in done.stdout) == (1, True)
