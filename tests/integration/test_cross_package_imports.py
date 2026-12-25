"""The modules of other SciTeX packages that this package uses exist under their names."""

import importlib

import pytest

# ===== AUTO-GENERATED: cross-package imports =====
CROSS_PACKAGE_IMPORTS = [
    "scitex_dev.cli",
]
# ===== END AUTO-GENERATED =====


@pytest.mark.parametrize("module_name", CROSS_PACKAGE_IMPORTS)
def test_cross_package_import_resolves(module_name):
    # Arrange
    root = module_name.split(".")[0]
    pytest.importorskip(root)
    # Act
    module = importlib.import_module(module_name)
    # Assert
    assert module.install_completion
