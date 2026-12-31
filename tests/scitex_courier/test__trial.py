"""The trials for other machines: they pass here, and they notice when something is broken."""

import json
import subprocess
import sys

import scitex_courier as courier
from scitex_courier import _trial


def trials_of(environment):
    """What check-machine of the package in ``environment`` says."""
    command = [sys.executable, "-m", "scitex_courier", "check-machine", "--size", "8", "--json"]
    done = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=300)
    return json.loads(done.stdout)["trials"]


def test_all_trials_pass_on_this_machine(tmp_path):
    # Arrange
    folder = tmp_path
    # Act
    facts = courier.check_machine(folder, size=8)
    # Assert
    assert ([t for t in facts["trials"] if not t["passed"]], len(facts["trials"]), list(folder.iterdir())) == (
        [],
        7,
        [],
    )


def test_a_package_that_accepts_changed_pieces_fails_the_trials(broken_package):
    # Arrange
    environment = broken_package(
        "_fragments.py", "InvalidTag:\n                    return False", "InvalidTag:\n                    return True"
    )
    # Act
    trials = trials_of(environment)
    # Assert
    assert not trials[1]["passed"]


def test_a_desk_that_cannot_cancel_fails_the_trials(broken_package):
    # Arrange
    environment = broken_package("_desk.py", 'entry["state"] = "cancelled"', "pass")
    # Act
    trials = trials_of(environment)
    # Assert
    assert [t["trial"] for t in trials if not t["passed"]] == [_trial._Trial.cancelled_device.__doc__]
