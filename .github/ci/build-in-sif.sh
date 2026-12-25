#!/usr/bin/env bash
# Runs inside the CI image: build the HTML pages, then the wheel and the sdist into ./dist.
set -euo pipefail

V="${1:-3.12}"
VENV="/opt/venv-$V"
PY="$VENV/bin/python"
test -x "$PY" || {
    echo "::error::baked python missing in $VENV — rebuild the SIF: scitex-container apptainer build ci-cpu"
    exit 1
}

export LC_ALL=C.UTF-8 LANG=C.UTF-8

TMPDIR="/tmp/build-scitex_courier-${GITHUB_RUN_ID:-0}-${GITHUB_RUN_ATTEMPT:-0}-$V"
export TMPDIR
rm -rf "${TMPDIR:?build scratch is empty}"
mkdir -p "$TMPDIR/site" "$TMPDIR/uv-cache" "$TMPDIR/scitex" "$TMPDIR/pycache"
export SCITEX_DIR="$TMPDIR/scitex"
export PYTHONPYCACHEPREFIX="$TMPDIR/pycache"

export UV_CACHE_DIR="$TMPDIR/uv-cache"
export XDG_CACHE_HOME="$TMPDIR"
export PIP_CACHE_DIR="$TMPDIR/pip-cache"

unset VIRTUAL_ENV || true

export PATH="$VENV/bin:$PATH"
echo "build: py=$("$PY" -V) target=$TMPDIR/site"

uv pip install --python "$PY" --target="$TMPDIR/site" build . --group docs

export PYTHONPATH="$TMPDIR/site${PYTHONPATH:+:$PYTHONPATH}"

rm -rf dist src/scitex_courier/_sphinx_html
"$PY" -m sphinx -W -b html -d "$TMPDIR/doctrees" docs/sphinx src/scitex_courier/_sphinx_html
"$PY" -m build --outdir dist

echo "=== built artifacts ==="
ls -l dist
test -n "$(ls -A dist 2>/dev/null)" || {
    echo "::error::python -m build produced no artifacts in dist/"
    exit 1
}

WHEEL="$(find dist -maxdepth 1 -name '*.whl' -print -quit)"
"$PY" - "$WHEEL" "${2:-}" <<'PYGATE'
import sys
import tomllib
import zipfile
from pathlib import Path

version = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
names = zipfile.ZipFile(sys.argv[1]).namelist()
if f"scitex_courier-{version}.dist-info/METADATA" not in names:
    raise SystemExit("::error::the wheel has another version than pyproject.toml")
if "scitex_courier/_sphinx_html/index.html" not in names:
    raise SystemExit("::error::the wheel holds no documentation")
if sys.argv[2] not in ("", f"v{version}"):
    raise SystemExit(f"::error::the tag {sys.argv[2]} is not the version {version}")
PYGATE
