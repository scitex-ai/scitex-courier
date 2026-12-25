"""The package starts, and starts fast."""

import subprocess
import sys

import pytest


@pytest.mark.smoke
def test_the_library_does_not_load_the_command_line():
    # Arrange
    code = "import sys, scitex_courier; print('click' in sys.modules, 'scitex_dev' in sys.modules)"
    # Act
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    # Assert
    assert done.stdout.split() == ["False", "False"]
