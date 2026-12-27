---
description: |
  [TOPIC] Python API
  [DETAILS] create_device, seal, wrap, unwrap, fetch, restore, Delivery, and the errors Incomplete and Untrusted.
tags: [scitex-courier-python-api]
---

# Python API

| Function | What it does |
| :--- | :--- |
| `create_device(path)` | Makes a key pair, writes the private key to `path`, returns the public key |
| `seal(source, relay, side)` | Writes the pieces into two folders, returns a `Delivery` that holds the key |
| `wrap(delivery, device, device_public, sender_private)` | Returns the message for one device, ready for JSON |
| `unwrap(message, device, device_private, sender_public)` | Checks the message, returns the `Delivery` |
| `fetch(delivery, sources, relay)` | Brings the pieces from relays (web servers), all at once; goes on where it stopped |
| `restore(delivery, relay, side, target)` | Checks every piece, then writes the file |

- `Delivery.wanted()` names the pieces to fetch from the relays.
- `Incomplete` has `.missing` and `.damaged`: fetch those pieces again.
- `Untrusted` means the other side or the content: fetching again does not help.
- `ValueError` and `OSError` are faults on your own side, such as a key file that cannot be read.
