"""The example runs as a user would run it, and its stored result is what it gives now."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).parents[2] / "examples"


@pytest.mark.e2e
def test_the_example_gives_the_stored_result(tmp_path):
    # Arrange
    env = {**os.environ, "COURIER": f"{sys.executable} -m scitex_courier"}
    # Act
    subprocess.run([EXAMPLES / "01_deliver_a_file.sh", tmp_path], env=env, check=True)
    # Assert
    assert (tmp_path / "result.txt").read_text() == (EXAMPLES / "01_deliver_a_file_out/result.txt").read_text()
