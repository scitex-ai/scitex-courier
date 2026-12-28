---
description: |
  [TOPIC] CLI Reference
  [DETAILS] create-device, seal-file, list-pieces, fetch-pieces, restore-file, offer-file, cancel-device, receive-file, serve-pieces, serve-status, check-machine, their options and exit codes.
tags: [scitex-courier-cli-reference]
---

# CLI Reference

| Command | What it does |
| :--- | :--- |
| `create-device PRIVATE [--public FILE] [--lock machine\|tpm]` | Makes a key pair |
| `seal-file SOURCE --relay --side --messages --sender --device NAME=FILE [--valid-hours]` | Makes the pieces and one message for each device |
| `list-pieces MESSAGE --device --key --sender` | Names the pieces to fetch from the relays |
| `fetch-pieces MESSAGE --device --key --sender --source URL --relay [--limit --wait]` | Brings the pieces from the relays |
| `restore-file MESSAGE --device --key --sender --relay --side --target` | Checks the pieces and writes the file |
| `offer-file SOURCE --desk --relay --side --notice --sender --device NAME=FILE` | Makes the pieces and keeps the messages at the desk |
| `cancel-device FILE_ID DEVICE --desk` | The device never gets the key, if it has not asked yet |
| `serve-pieces --port [--host --relay --side --desk]` | Gives the pieces and the key to other machines |
| `receive-file NOTICE --inbox --device --key --sender --source URL --desk URL` | Pieces first, key last, then the file |
| `serve-status --port [--inbox … --desk …]` | A page with the state of all deliveries, for this machine |
| `check-machine [--size MIB --folder DIR]` | Tries deliveries with planted faults on this machine |

`scitex-courier --passphrase-file FILE COMMAND …` gives the passphrase of your private key.

All commands take `--json`; those that write take `--dry-run`. None ever asks a question.

| Exit code | Meaning |
| :--- | :--- |
| 0 | Done |
| 1 | A fault on this side |
| 2 | Wrong use of the command |
| 3 | Pieces are missing or damaged; their names are on stdout |
| 4 | Not to be trusted |
| 5 | Refused by the desk, over the time limit, or too late to cancel |
