#!/usr/bin/env bash
# Run one script of this folder inside the CI image. SCITEX_CI_SIF names the image, SCITEX_CI_SIF_SHA256
# its hash, SCITEX_CI_APPTAINER the apptainer program if it is not on PATH.
# Usage: exec-in-sif.sh build-in-sif.sh 3.12
set -euo pipefail

INNER="${1:?inner script name required (relative to .github/ci/)}"
shift || true


APPTAINER_VAR="${SCITEX_CI_APPTAINER:-}"
APPTAINER_VAR="${APPTAINER_VAR/#\~/$HOME}"
SIF="${SCITEX_CI_SIF:?SCITEX_CI_SIF not set (repo Actions Variable)}"
SIF="${SIF/#\~/$HOME}"
SIF_SHA256="${SCITEX_CI_SIF_SHA256:?SCITEX_CI_SIF_SHA256 not set (repo Actions Variable)}"

if [ -n "$APPTAINER_VAR" ] && [ -x "$APPTAINER_VAR" ]; then
    APPTAINER="$APPTAINER_VAR"
    APPTAINER_FROM="SCITEX_CI_APPTAINER"
elif APPTAINER="$(command -v apptainer 2>/dev/null)"; then
    APPTAINER_FROM="PATH"
else
    echo "::error::no apptainer on this runner. Tried (1) SCITEX_CI_APPTAINER=${SCITEX_CI_APPTAINER:-<unset>} (expanded to '${APPTAINER_VAR:-<empty>}') — not an executable; (2) 'apptainer' on PATH ($PATH) — not found. Install apptainer on this runner, or point SCITEX_CI_APPTAINER at a working shim. Running the job outside the SIF on a bare-runner install is NOT an acceptable fallback."
    exit 1
fi

[ -f "$SIF" ] || {
    echo "::error::CI SIF missing at $SIF — rebuild it: scitex-container apptainer build ci-cpu"
    exit 1
}

ACTUAL_SIF_SHA256="$(sha256sum "$SIF" | awk '{print $1}')"
if [ "$ACTUAL_SIF_SHA256" != "$SIF_SHA256" ]; then
    echo "::error::CI SIF digest mismatch at $SIF: expected $SIF_SHA256, got $ACTUAL_SIF_SHA256. Synchronize the versioned image before accepting jobs; running an unverified image is forbidden."
    exit 1
fi

CI_JOB_BASE="${RUNNER_TEMP:?RUNNER_TEMP must name spacious job scratch}"
case "$CI_JOB_BASE" in
    /*) ;;
    *) echo "::error::RUNNER_TEMP must be an absolute directory"; exit 1 ;;
esac
case "$CI_JOB_BASE:$PWD" in
    *','*|*$'\n'*) echo "::error::CI bind paths contain unsupported separators"; exit 1 ;;
esac
case "$CI_JOB_BASE" in
    *':'*) echo "::error::RUNNER_TEMP contains an unsupported bind separator"; exit 1 ;;
esac
case "$PWD" in
    *':'*) echo "::error::checkout path contains an unsupported bind separator"; exit 1 ;;
esac
[ -d "$CI_JOB_BASE" ] && [ -w "$CI_JOB_BASE" ] || {
    echo "::error::RUNNER_TEMP is not an existing writable job directory: $CI_JOB_BASE"
    exit 1
}
CI_AVAILABLE_KB="$(df -Pk "$CI_JOB_BASE" | awk 'NR == 2 {print $4}')"
case "$CI_AVAILABLE_KB" in
    ''|*[!0-9]*) echo "::error::cannot establish free space for job scratch"; exit 1 ;;
esac
[ "$CI_AVAILABLE_KB" -ge 2097152 ] || {
    echo "::error::job scratch needs at least 2 GiB available: $CI_JOB_BASE (${CI_AVAILABLE_KB} KiB free)"
    exit 1
}
CI_JOB_ROOT="$(mktemp -d "$CI_JOB_BASE/scitex-courier-sif.XXXXXXXX")"
export APPTAINER_TMPDIR="$CI_JOB_ROOT/apptainer-tmp"
export APPTAINER_CACHEDIR="$CI_JOB_ROOT/apptainer-cache"
export APPTAINER_CONFIGDIR="$CI_JOB_ROOT/apptainer-config"
mkdir -p "$CI_JOB_ROOT/tmp" "$APPTAINER_TMPDIR" "$APPTAINER_CACHEDIR" "$APPTAINER_CONFIGDIR"
export APPTAINERENV_TMPDIR=/tmp

APPTAINER_ARGV=(exec --pwd "$PWD" --bind "$PWD:$PWD" --bind "$CI_JOB_ROOT/tmp:/tmp")
echo "exec-in-sif: apptainer=$APPTAINER (via $APPTAINER_FROM)"
echo "exec-in-sif: sif=$SIF"
echo "exec-in-sif: sif_sha256=$ACTUAL_SIF_SHA256 (verified)"
echo "exec-in-sif: job_scratch=$CI_JOB_ROOT (available=${CI_AVAILABLE_KB} KiB)"
echo "exec-in-sif: APPTAINER_TMPDIR=$APPTAINER_TMPDIR"
echo "exec-in-sif: + $APPTAINER ${APPTAINER_ARGV[*]} $SIF bash .github/ci/$INNER $*"

exec "$APPTAINER" "${APPTAINER_ARGV[@]}" "$SIF" bash ".github/ci/$INNER" "$@"
