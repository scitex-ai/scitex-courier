---
name: scitex-courier
description: |
  [WHAT] Encrypt a file into pieces of one size so that the relays that carry them cannot read it, and restore it on the devices it was meant for. A prototype that no outside person has reviewed.
  [WHEN] Use when the user asks to "send a file through a relay that must not read it", "split a file into encrypted pieces", "restore a delivered file", or asks which pieces are missing.
  [HOW] `scitex-courier seal-file` and `scitex-courier restore-file`, or `import scitex_courier` with `seal`, `wrap`, `unwrap`, `fetch`, `restore`.
tags: [scitex-courier]
primary_interface: cli
interfaces:
  python: 2
  cli: 2
  mcp: 0
  skills: 2
  http: 0
---

# scitex-courier

Tell the user that this is a prototype and must not protect real secrets yet, and read the limits before you
recommend it. It makes, fetches and checks the pieces; the relays are your own web servers or folders.

## Pages

- [01_installation.md](01_installation.md) — install and check
- [02_quick-start.md](02_quick-start.md) — one file for one device
- [03_python-api.md](03_python-api.md) — the six functions and the two errors
- [04_cli-reference.md](04_cli-reference.md) — the commands and exit codes
- [10_limits.md](10_limits.md) — what it does not do
