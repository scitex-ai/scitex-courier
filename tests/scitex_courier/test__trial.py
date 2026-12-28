"""The trials for other machines: they pass here, and they notice when something is broken."""

import scitex_courier as courier
from scitex_courier import _trial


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


def test_a_package_that_accepts_changed_pieces_fails_the_trials(tmp_path, monkeypatch):
    # Arrange
    def accept_all(self, side=False):
        return dict.fromkeys(self.side if side else self.wanted(), bool)

    monkeypatch.setattr(courier.Delivery, "_checks", accept_all)
    # Act
    facts = courier.check_machine(tmp_path, size=8)
    # Assert
    assert (facts["passed"], facts["trials"][1]["passed"]) == (False, False)


def test_a_desk_that_cannot_cancel_fails_the_trials(tmp_path, monkeypatch):
    # Arrange
    monkeypatch.setattr(_trial.Desk, "cancel", lambda *_: True)
    # Act
    facts = courier.check_machine(tmp_path, size=8)
    # Assert
    assert [t["trial"] for t in facts["trials"] if not t["passed"]] == [_trial._Trial.cancelled_device.__doc__]
