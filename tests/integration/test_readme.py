"""The README is the first thing a user copies from: its example has to run."""

import os
import re
import subprocess
import sys
from pathlib import Path

import scitex_courier as courier


def test_the_example_of_the_readme_runs_as_written(tmp_path):
    # Arrange
    text = (Path(__file__).parents[2] / "README.md").read_text(encoding="utf-8")
    code = re.search(r"```python\n(.*?)```", text, re.S)[1]
    data = os.urandom(3_300_000)
    (tmp_path / "movie.mp4").write_bytes(data)
    env = {**os.environ, "PYTHONPATH": str(Path(courier.__file__).parents[1])}
    # Act
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, check=True)
    # Assert
    assert (tmp_path / "restored.mp4").read_bytes() == data
