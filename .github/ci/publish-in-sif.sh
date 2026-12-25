#!/usr/bin/env bash
# Runs inside the CI image: publish ./dist to PyPI with a short-lived token (OIDC trusted publishing).
set -euo pipefail

V="${1:-3.12}"
VENV="/opt/venv-$V"
PY="$VENV/bin/python"
test -x "$PY" || {
    echo "::error::baked python missing in $VENV — rebuild the SIF: scitex-container apptainer build ci-cpu"
    exit 1
}

export LC_ALL=C.UTF-8 LANG=C.UTF-8

if [ ! -d dist ] || [ -z "$(ls -A dist 2>/dev/null)" ]; then
    echo "::error::dist/ is empty — nothing to publish (download the build artifact first)"
    exit 1
fi
echo "=== dist to publish ==="
ls -l dist

TMPDIR="/tmp/publish-scitex_courier-${GITHUB_RUN_ID:-0}-${GITHUB_RUN_ATTEMPT:-0}-$V"
export TMPDIR
rm -rf "${TMPDIR:?publish scratch is empty}"
mkdir -p "$TMPDIR/site" "$TMPDIR/uv-cache" "$TMPDIR/scitex" "$TMPDIR/pycache"
export SCITEX_DIR="$TMPDIR/scitex"
export PYTHONPYCACHEPREFIX="$TMPDIR/pycache"
export UV_CACHE_DIR="$TMPDIR/uv-cache"
export XDG_CACHE_HOME="$TMPDIR"
export PIP_CACHE_DIR="$TMPDIR/pip-cache"
unset VIRTUAL_ENV || true
export PATH="$VENV/bin:$PATH"

: "${ACTIONS_ID_TOKEN_REQUEST_TOKEN:?ACTIONS_ID_TOKEN_REQUEST_TOKEN not set — the publish job needs 'permissions: id-token: write'}"
: "${ACTIONS_ID_TOKEN_REQUEST_URL:?ACTIONS_ID_TOKEN_REQUEST_URL not set — the publish job needs 'permissions: id-token: write'}"

echo "=== minting OIDC JWT (audience=pypi) ==="
JWT="$(curl -fsS \
    -H "Authorization: bearer ${ACTIONS_ID_TOKEN_REQUEST_TOKEN}" \
    "${ACTIONS_ID_TOKEN_REQUEST_URL}&audience=pypi" |
    "$PY" -c 'import sys,json; print(json.load(sys.stdin)["value"])')"
test -n "$JWT" || {
    echo "::error::OIDC JWT request returned an empty token"
    exit 1
}
echo "OIDC JWT obtained (length=${#JWT})"

echo "=== exchanging JWT at PyPI mint-token endpoint ==="
MINT_RESP="$(curl -sS -X POST https://pypi.org/_/oidc/mint-token \
    -d "{\"token\":\"${JWT}\"}")"
MINTED="$(printf '%s' "$MINT_RESP" |
    "$PY" -c 'import sys,json; d=json.load(sys.stdin); print(d.get("token",""))')"
if [ -z "$MINTED" ]; then
    echo "::error::PyPI mint-token returned no token."
    echo "--- PyPI mint-token response body (raw) ---"
    printf '%s\n' "$MINT_RESP"
    echo "--- (pretty, best-effort) ---"
    printf '%s' "$MINT_RESP" |
        "$PY" -c 'import sys,json; print(json.dumps(json.load(sys.stdin), indent=2))' \
            2>/dev/null || true
    exit 1
fi
echo "PyPI token minted (length=${#MINTED})"

echo "=== installing twine (--target) ==="
uv pip install --python "$PY" --target="$TMPDIR/site" twine ||
    "$PY" -m pip install --target="$TMPDIR/site" twine
export PYTHONPATH="$TMPDIR/site${PYTHONPATH:+:$PYTHONPATH}"

echo "=== twine upload dist/* ==="
TWINE_USERNAME="__token__" TWINE_PASSWORD="$MINTED" \
    "$PY" -m twine upload --non-interactive --disable-progress-bar dist/*

echo "PUBLISH-OK: scitex-courier dist/* uploaded to PyPI via manual OIDC trusted publishing"
