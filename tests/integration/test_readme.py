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


def test_the_later_examples_of_the_readme_run_against_a_real_relay(tmp_path):
    # Arrange
    text = (Path(__file__).parents[2] / "README.md").read_text(encoding="utf-8")
    first, fetch, desk = re.findall(r"```python\n(.*?)```", text, re.S)
    (tmp_path / "movie.mp4").write_bytes(os.urandom(3_300_000))
    env = {**os.environ, "PYTHONPATH": str(Path(courier.__file__).parents[1])}
    serve = (
        "import functools, http.server, threading\n"
        "class Quiet(http.server.SimpleHTTPRequestHandler):\n"
        "    def log_message(self, *args): pass\n"
        "handler = functools.partial(Quiet, directory=\"to-relays\")\n"
        "relay = http.server.ThreadingHTTPServer((\"127.0.0.1\", 0), handler)\n"
        "threading.Thread(target=relay.serve_forever, daemon=True).start()\n"
        "public_b = courier.create_device(\"b.pem\")\n"
    )
    after = (
        "answered = courier.unwrap(message, \"a\", \"a.pem\", public_sender)\n"
        "courier.restore(answered, \"from-relays\", \"separate-path\", \"again.mp4\")\n"
    )
    code = "\n".join([first, serve, fetch, desk, after])
    code = re.sub(r"\"http://relay-\d:8000/pieces\"", "f\"http://127.0.0.1:{relay.server_port}\"", code)
    # Act
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, check=True, timeout=60)
    # Assert
    assert (tmp_path / "again.mp4").read_bytes() == (tmp_path / "movie.mp4").read_bytes()
