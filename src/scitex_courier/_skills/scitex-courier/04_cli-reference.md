---
description: |
  [TOPIC] CLI Reference
  [DETAILS] create-device, seal-file, list-pieces, fetch-pieces, restore-file, their options and exit codes.
tags: [scitex-courier-cli-reference]
---

# CLI Reference

| Command | What it does |
| :--- | :--- |
| `create-device PRIVATE [--public FILE]` | Makes a key pair |
| `seal-file SOURCE --relay --side --messages --sender --device NAME=FILE [--valid-hours]` | Makes the pieces and one message for each device |
| `list-pieces MESSAGE --device --key --sender` | Names the pieces to fetch from the relays |
| `fetch-pieces MESSAGE --device --key --sender --source URL --relay [--limit --wait]` | Brings the pieces from the relays |
| `restore-file MESSAGE --device --key --sender --relay --side --target` | Checks the pieces and writes the file |

All commands take `--json`; those that write take `--dry-run`. None ever asks a question.

| Exit code | Meaning |
| :--- | :--- |
| 0 | Done |
| 1 | A fault on this side |
| 2 | Wrong use of the command |
| 3 | Pieces are missing or damaged; their names are on stdout |
| 4 | Not to be trusted |
