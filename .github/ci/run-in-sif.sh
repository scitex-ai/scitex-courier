#!/usr/bin/env bash
# Runs inside the CI image: install this checkout into a new environment and run the tests.
set -euo pipefail

V="${1:?python version arg required (3.11/3.12/3.13)}"
VENV="/opt/venv-$V"
PY="$VENV/bin/python"
[ -x "$PY" ] || { echo "::error::baked Python missing: $PY"; exit 1; }
export LC_ALL=C.UTF-8 LANG=C.UTF-8
export TMPDIR="/tmp/ci-scitex_courier-${GITHUB_RUN_ID:-0}-${GITHUB_RUN_ATTEMPT:-0}-$V"
rm -rf "${TMPDIR:?test scratch is empty}"
mkdir -p "$TMPDIR/uv-cache" "$TMPDIR/pip-cache" \
    "$TMPDIR/scitex" "$TMPDIR/pycache"
export SCITEX_DIR="$TMPDIR/scitex"
export PYTHONPYCACHEPREFIX="$TMPDIR/pycache"
export UV_CACHE_DIR="$TMPDIR/uv-cache" XDG_CACHE_HOME="$TMPDIR"
export PIP_CACHE_DIR="$TMPDIR/pip-cache"
export COVERAGE_FILE="$TMPDIR/.coverage"
unset VIRTUAL_ENV || true
"$PY" -m venv "$TMPDIR/venv"
PY="$TMPDIR/venv/bin/python"
export PATH="$TMPDIR/venv/bin:$VENV/bin:$PATH"
uv pip install --python "$PY" -e ".[all]" --group dev
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
exec nice -n 19 ionice -c 3 "$PY" -m pytest tests/ -q \
    --cov=src/scitex_courier --cov-report="xml:$TMPDIR/coverage.xml" --cov-report=term \
    -p no:cacheprovider
