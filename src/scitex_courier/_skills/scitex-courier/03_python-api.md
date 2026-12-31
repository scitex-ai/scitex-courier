---
description: |
  [TOPIC] Python API
  [DETAILS] create_device, seal, wrap, unwrap, fetch, restore, Delivery, and the errors Incomplete and Untrusted.
tags: [scitex-courier-python-api]
---

# Python API

| Function | What it does |
| :--- | :--- |
| `create_device(path, passphrase=None, locks=())` | Makes separate signing and encryption keys, writes the private keys to `path`, and returns the public key file as bytes. Locks: `"machine"`, `"tpm"` |
| `KeyFile(path, passphrase)` | Stands for a private key file with a passphrase, wherever a path is taken |
| `seal(source, relay, side)` | Writes the pieces into two folders, returns a `Delivery` that holds the key |
| `wrap(delivery, device, device_public, sender_private)` | Returns the message for one device, ready for JSON |
| `unwrap(message, device, device_private, sender_public)` | Checks the message, returns the `Delivery` |
| `fetch(delivery, sources, relay)` | Brings the pieces from relays (web servers), all at once; goes on where it stopped |
| `restore(delivery, relay, side, target)` | Checks every piece, then writes the file |

To cancel a device until it has the key:

| Function | What it does |
| :--- | :--- |
| `Desk(folder, sender_private=None)` | The sender's desk; it keeps no key of a file. Only `hold` needs the private key |
| `Desk.hold(delivery, devices, expires=None)` | Keeps one message for each device |
| `Desk.cancel(file_id, device)` | `True`: this device never gets the key. `False`: too late |
| `Desk.answer(request)` | The message for the device that asks, or `Refused` |
| `Desk.states(file_id)`, `Desk.files()` | Who waits, has the key, is cancelled or expired |
| `announce(delivery, relay, sender_private)` | A signed list of the pieces, without a key |
| `read_notice(notice, sender_public)` | Checks that list; give the result to `fetch` |
| `request_key(file_id, device, device_private)` | The signed request of a device |

Both sides over HTTP:

| Class | What it does |
| :--- | :--- |
| `PieceServer(host, port, relay=, side=, desk=)` | Gives pieces by name, and the key from the desk; `serve_forever()` |
| `Inbox(folder, device, device_private, sender_public)` | `take(notice)`, then `receive(file_id, relays, desk)` returns the path of the file; `status(file_id)` |
| `StatusServer(port, inbox=, desk=)` | A page, `/status` and `/log`, for this machine only |

- `Delivery.wanted()` names the pieces to fetch from the relays.
- `Incomplete` has `.missing` and `.damaged`: fetch those pieces again.
- `Expired` is an `Untrusted`: the time that the sender set (`wrap(..., expires=...)`) is over.
- `Untrusted` means the other side or the content: fetching again does not help.
- `ValueError` and `OSError` are faults on your own side, such as a key file that cannot be read.
