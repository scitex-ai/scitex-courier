"""Sphinx configuration for scitex-courier."""

from importlib.metadata import version as installed_version

project = "scitex-courier"
author = "SciTeX Inc."
copyright = "2026, SciTeX Inc."
version = release = installed_version("scitex-courier")

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.viewcode",
    "myst_parser",
    "sphinx_autodoc_typehints",
    "sphinx_click",
    "sphinx_copybutton",
    "sphinx_rtd_theme",
]
exclude_patterns = ["_build"]
source_suffix = {".rst": "restructuredtext", ".md": "markdown"}

html_theme = "sphinx_rtd_theme"
html_title = f"{project} v{release}"
html_context = {
    "display_github": True,
    "github_user": "scitex-ai",
    "github_repo": "scitex-courier",
    "github_version": "main",
    "conf_py_path": "/docs/sphinx/",
}
