#!/usr/bin/env bash
# Run every example of this folder.
set -euo pipefail
cd "$(dirname "$0")"

for example in [0-9][0-9]_*.sh; do
    [ "$example" = "00_run_all.sh" ] && continue
    echo "=== $example"
    "./$example"
done
