"""The rule that keeps parts under the GPL out of the container."""

import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def collect():
    path = Path(__file__).parents[2] / "containers" / "collect.py"
    spec = importlib.util.spec_from_file_location("collect", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("licence", "refused"),
    [
        ("GPL-3.0-or-later", True),
        ("GPL-2.0-or-later AND LGPL-2.1-or-later", True),
        ("AGPL-3.0-only", True),
        ("GNU General Public License v3 (GPLv3)", True),
        ("GNU Lesser General Public License v2 or later", True),
        ("GPL-3.0-or-later WITH GCC-exception-3.1", True),
        ("MIT", False),
        ("Apache-2.0 OR BSD-3-Clause", False),
        ("PSF-2.0", False),
    ],
)
def test_the_rule_knows_the_licences(collect, licence, refused):
    # Arrange
    rule = collect.COPYLEFT
    # Act
    found = rule.search(licence) is not None
    # Assert
    assert found == refused
