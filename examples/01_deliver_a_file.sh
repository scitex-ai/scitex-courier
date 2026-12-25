#!/usr/bin/env bash
# Deliver one file to one device over two folders, then show what happens when a piece is lost.
set -euo pipefail

COURIER="${COURIER:-scitex-courier}" # COURIER="python -m scitex_courier" also works
OUT="${1:-$(cd "$(dirname "$0")" && pwd)/01_deliver_a_file_out}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT"
cd "$WORK"

head -c 3300000 /dev/urandom >movie.mp4

# each device, once
$COURIER create-device sender.pem --public sender.pub
$COURIER create-device a.pem --public a.pub

# the sender
$COURIER seal-file movie.mp4 --relay to-relays --side side --messages messages \
    --sender sender.pem --device a=a.pub

# the receiver; one piece is lost on the way
as_a=(--device a --key a.pem --sender sender.pub)
wanted="$($COURIER list-pieces messages/a.json "${as_a[@]}")"
lost="${wanted%%$'\n'*}" # the first line
mv "to-relays/$lost" lost
code=0
$COURIER restore-file messages/a.json "${as_a[@]}" --relay to-relays --side side --target got.mp4 || code=$?
echo "exit code with a lost piece: $code"

mv lost "to-relays/$lost"
$COURIER restore-file messages/a.json "${as_a[@]}" --relay to-relays --side side --target got.mp4
cmp movie.mp4 got.mp4

{
    echo "exit code with a lost piece: $code"
    echo "pieces for the relays: $(ls to-relays | wc -l | tr -d ' ')"
    echo "the restored file is the same: yes"
} >"$OUT/result.txt"
cat "$OUT/result.txt"
