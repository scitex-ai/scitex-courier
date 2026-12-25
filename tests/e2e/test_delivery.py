"""A whole delivery with separate processes, as on separate machines."""

import subprocess
import sys

import pytest


@pytest.mark.e2e
def test_a_file_travels_from_one_folder_to_another(tmp_path):
    # Arrange
    def run(*arguments):
        subprocess.run([sys.executable, "-m", "scitex_courier", *arguments], cwd=tmp_path, check=True)

    (tmp_path / "source").write_bytes(b"0123456789" * 50_000)
    run("create-device", "sender.pem", "--public", "sender.pub")
    run("create-device", "a.pem", "--public", "a.pub")
    folders = ("--relay", "relay", "--side", "side")
    # Act
    run("seal-file", "source", *folders, "--messages", "messages", "--sender", "sender.pem", "--device", "a=a.pub")
    who = ("--device", "a", "--key", "a.pem", "--sender", "sender.pub")
    run("restore-file", "messages/a.json", *who, *folders, "--target", "target")
    # Assert
    assert (tmp_path / "target").read_bytes() == (tmp_path / "source").read_bytes()
