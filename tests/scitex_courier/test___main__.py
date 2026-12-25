"""``python -m scitex_courier`` is the same program."""

import subprocess
import sys

import scitex_courier as courier


def test_the_module_runs_as_a_program():
    # Arrange
    command = [sys.executable, "-m", "scitex_courier", "--version"]
    # Act
    done = subprocess.run(command, capture_output=True, text=True)
    # Assert
    assert done.stdout.strip() == f"scitex-courier/{courier.__version__}"
