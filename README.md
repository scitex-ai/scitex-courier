# scitex-courier

<p align="center">
  <a href="https://scitex.ai">
    <img src="docs/scitex-icon-navy-inverted.png" alt="SciTeX" width="80">
  </a>
</p>

<p align="center"><b>Deliver a file through relays that must not be able to read it.</b></p>

<p align="center">
  <a href="https://scitex-courier.readthedocs.io/">Full Documentation</a> · <code>uv pip install scitex-courier</code>
</p>

<!-- scitex-badges:start -->
<p align="center">
  <a href="https://pypi.org/project/scitex-courier/"><img src="https://img.shields.io/pypi/v/scitex-courier?label=pypi" alt="pypi"></a>
  <a href="https://pypi.org/project/scitex-courier/"><img src="https://img.shields.io/pypi/pyversions/scitex-courier?label=python" alt="python"></a>
  <a href="https://scitex-courier.readthedocs.io/"><img src="https://img.shields.io/readthedocs/scitex-courier?label=docs" alt="docs"></a>
</p>
<p align="center">
  <a href="https://github.com/scitex-ai/scitex-courier/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/scitex-ai/scitex-courier/ci.yml?branch=main&label=tests" alt="tests"></a>
  <a href="https://codecov.io/gh/scitex-ai/scitex-courier"><img src="https://img.shields.io/codecov/c/github/scitex-ai/scitex-courier/develop?label=cov" alt="cov"></a>
</p>
<!-- scitex-badges:end -->

> **Stage: prototype.** The parts are standard (AES-256-GCM, HKDF, RSA-OAEP and RSA-PSS with 3072 bits, SHA-256, from the Python package `cryptography`). How they are put together was attacked by an AI reviewer and corrected; no outside person has reviewed it. Do not protect real secrets with it yet.

---

## Problem and Solution

| # | Problem | Solution |
|---|---------|----------|
| 1 | **Relays can read.** A file often travels over machines you do not control, and they can read what they store. | **No key for relays.** A relay gets only encrypted pieces of one size, under names that say nothing. |
| 2 | **Pieces get lost** or are changed on the way, and the receiver notices too late. | **Checked first.** Nothing is written before every piece is checked; missing and damaged ones are named. |
| 3 | **Shared keys.** When several receivers have the key of a file, each of them could forge it for the others. | **Signed content.** The sender signs what the file contains, separately for each device. |

## Quick Start

```python
import json
import scitex_courier as courier

# each device, once: the private key stays in the file, the public key goes to the others
public_a = courier.create_device("a.pem")
public_sender = courier.create_device("sender.pem")

# sender
delivery = courier.seal("movie.mp4", relay="to-relays", side="separate-path")
message = json.dumps(courier.wrap(delivery, "a", public_a, "sender.pem"))  # for device a only

# receiver a, when the message and both folders have arrived
delivery = courier.unwrap(json.loads(message), "a", "a.pem", public_sender)
courier.restore(delivery, "to-relays", "separate-path", "restored.mp4")
```

- `delivery.wanted()` names the pieces to fetch from the relays.
- `restore` checks everything before it writes the first byte. `Incomplete` names the pieces to fetch again; `Untrusted` means that fetching single pieces again does not help: empty the folders and start anew.
- `seal` stages pieces inside each destination, including mount points. Configure sync tools to ignore `.scitex-courier-*`.
- How the folders and the message travel is up to you (a sync program, a disk). If the relays run a web server, `fetch` brings the pieces.

### Make a copied disk useless

```bash
scitex-courier --passphrase-file secret.txt create-device a.pem --public a.pub --lock machine
```

| Lock | The key opens only | Needs |
| :--- | :--- | :--- |
| `--passphrase-file` | with the passphrase | the same option before every later command |
| `--lock machine` | on the machine with this hardware number | an Arm board such as a Raspberry Pi, or root on a PC |
| `--lock tpm` | with the TPM of this machine | a TPM and the programs of `tpm2-tools` |

<p align="center"><sub><b>Table 1.</b> Locks can be combined; then all of them are needed. Without a lock, a copy of the key file is as good as the file.</sub></p>

In Python: `create_device("a.pem", passphrase="…", locks=["machine"])`, then `KeyFile("a.pem", "…")` in place of the path.

### Fetch the pieces from several relays

```python
courier.fetch(delivery, ["http://relay-1:8000/pieces", "http://relay-2:8000/pieces"], "from-relays", limit=500_000)
```

- **A relay is any web server** that gives out its folder of pieces, for example `python3 -m http.server`.
- **All relays at once.** What one relay lacks, damages or sends too slowly comes from another one.
- **Goes on after a break.** Call it again: pieces that are there are checked and kept.
- **Leaves room on the line.** `limit` is the highest speed of all relays together, in bytes per second.
- **Checked on arrival.** A piece that does not open with the key is never saved.

### Cancel a device until it has the key

```python
import time

# sender: the desk keeps one message for each device, and no key of the file
desk = courier.Desk("desk", "sender.pem")
desk.hold(delivery, {"a": public_a, "b": public_b}, expires=int(time.time()) + 7 * 86400)
notice = courier.announce(delivery, "to-relays", "sender.pem")  # no key inside: it may take any way
desk.cancel(delivery.file_id, "b")  # True: b never gets the key from this desk. False: too late

# receiver a: fetch and check everything first, ask for the key last
known = courier.read_notice(notice, public_sender)
courier.fetch(known, ["http://relay-1:8000/pieces"], "from-relays")
request = courier.request_key(known.file_id, "a", "a.pem")

# sender
message = desk.answer(request)  # Refused if a was cancelled or the time is over
```

How the notice, the request and the message travel is up to you, or leave it to the two sides below.

### Let both sides do it, and watch

```bash
# sender: offer the file, then give out the first pieces and the key; b can be cancelled until it has asked
scitex-courier offer-file movie.mp4 --desk desk --relay to-relays --side side --notice movie.notice \
    --sender sender.pem --device a=a.pub --device b=b.pub --valid-hours 168
scitex-courier serve-pieces --host 0.0.0.0 --port 8000 --side side --desk desk   # needs no private key
scitex-courier cancel-device FILE_ID b --desk desk

# relay: give out the folder of pieces
scitex-courier serve-pieces --host 0.0.0.0 --port 8000 --relay pieces

# receiver a: pieces first, key last, then the file; after a break run it again
scitex-courier receive-file movie.notice --inbox inbox --device a --key a.pem --sender sender.pub \
    --source http://relay-1:8000/pieces --source http://relay-2:8000/pieces --desk http://sender:8000

# either side: a page with the state of all deliveries, on this machine only
scitex-courier serve-status --port 8080 --inbox inbox --device a --key a.pem --sender sender.pub
```

- `http://127.0.0.1:8080/` shows it, `/status` and `/log` give the same as JSON.
- The desk and the inbox each write `log.jsonl` in their folder: who got a key, who was refused, what arrived.
- In Python: `Desk`, `Inbox`, `PieceServer` and `StatusServer`.

## Installation

```bash
uv pip install scitex-courier
```

Needs Linux or macOS and Python 3.11 or later. `scitex-courier[all]` adds only the command `install-shell-completion` and brings many more packages with it.

### Does it work on this machine?

```bash
scitex-courier check-machine --size 1024 --folder /data
```

It makes a file of 1024 MiB and delivers it several times inside this machine: with a relay that changes every piece, a line that breaks in every third piece, a speed limit, a stop in the middle, a cancelled device and changed messages. It prints PASS or FAIL for each, the speed and the highest memory use.

### Container

```bash
docker build -f containers/Dockerfile -t scitex-courier .
docker run --rm -v "$PWD:/data" --user "$(id -u):$(id -g)" scitex-courier --help
```

The container holds Python, what the program needs, and nothing else: no shell and no package manager. The build writes the licence of every part into `/licences.json` and fails when a part other than scitex-courier itself is under the GPL, LGPL or AGPL. The list names packages; it does not look inside their compiled files. Built and tried on x86-64 only. The lock `tpm` does not work in it.

## Architecture

```mermaid
flowchart LR
    S["sender"] -->|"(1) most pieces"| R1["relay"] --> R2["relay"] --> E["receiver"]
    S -->|"(2) message with the key, configuration, first pieces"| E
```

<p align="center"><sub><b>Figure 1.</b> The relays carry encrypted pieces. The key, the configuration and the first pieces take a separate path and never pass through a relay.</sub></p>

## 3 Interfaces

<details open>
<summary><strong>Python API</strong></summary>

<br>

`create_device`, `seal`, `wrap`, `unwrap`, `fetch`, `restore`, `Desk` with `announce`, `read_notice` and `request_key`, `Inbox`, `PieceServer`, `StatusServer` and `check_machine`, as above. [Reference](https://scitex-courier.readthedocs.io/en/latest/api/scitex_courier.html)

</details>

<details>
<summary><strong>Command line</strong></summary>

<br>

```bash
scitex-courier create-device sender.pem --public sender.pub
scitex-courier create-device a.pem --public a.pub
scitex-courier seal-file movie.mp4 --relay to-relays --side side --messages messages --sender sender.pem --device a=a.pub
scitex-courier fetch-pieces messages/a.json --device a --key a.pem --sender sender.pub --source http://relay:8000/pieces --relay from-relays
scitex-courier restore-file messages/a.json --device a --key a.pem --sender sender.pub --relay from-relays --side side --target restored.mp4
```

Exit code 3: pieces are missing or damaged, and their names are printed. Exit code 4: not to be trusted. Exit code 5: refused, over the time limit, or too late to cancel. [Reference](https://scitex-courier.readthedocs.io/en/latest/cli_reference.html)

</details>

<details>
<summary><strong>Skills for AI agents</strong></summary>

<br>

`scitex-courier dev skills list` shows the pages that come with the package. There is no MCP server; agents use the command line.

</details>

## What it does not do

- It is encryption, not secret sharing: whoever has the key reads every relay piece. Holding back the first pieces hides only those.
- Without a lock the private key of a device lies unencrypted in its file (mode 0600). Whoever copies it can open every message for that device, also old ones.
- A lock protects a copy of the disk, not a running machine that somebody else controls: there the program itself can open the key. The lock `machine` is weaker than `tpm`: a hardware number is no secret, and whoever knows it can imitate the machine.
- A locked key is gone when its machine, its TPM or its passphrase is gone. There is no second way in: make a new device.
- A disk you hand over can still show in which order the pieces were made (creation times). Copy the pieces to it, sorted by name.
- It does not hide how large the file is, or that something is being sent.
- `fetch` hides the content from a relay, not the visit: a relay sees who asks, when, and which pieces belong together. Over `http://` everybody on the line sees that too.
- A relay can hold back pieces or send them slowly. `fetch` then takes them from the others; if there is no other, you wait.
- It does not take a key back: a device that has the message keeps the key, and with it every piece it can get. With `Desk` you can cancel a device until then, not after.
- A time limit (`expires`) is a rule that the program of the device keeps, by the clock of the device. It is not a lock: whoever has the message and another program, or sets the clock back, can still open it.
- Cancelling deletes the message at the desk. Copies of the desk folder (a backup, a snapshot) still have it.
- The desk believes a device that asks early. That all pieces have arrived is a promise of the device.
- The web servers speak plain HTTP. Pieces and keys are encrypted and signed anyway, but others on the line see which pieces and when. Put a web server with TLS before `PieceServer` if that matters. They are small and not built against floods of visitors.
- A refusal of the desk is not signed. Over `http://` somebody on the line can send a false one; the inbox then shows "refused" until you call it again.
- Every device has the same key of the file. A device that can also change what a relay gives out can make pieces that open but are wrong. The file is then refused, never restored; without a notice, empty the folders and fetch everything anew from other relays.
- The status page has no password: every user of the machine can open it. It shows device names and states, no content and no key.
- A message without a time limit stays valid. Remember the `file_id` you have accepted, or look at `created`.
- The names of the devices and their public keys must be exchanged in a way you trust.
- New devices use separate RSA keys for signing and encryption. Courier 0.3.0 can still use single-key PEM files from earlier releases. Upgrade both sides before exchanging new key files.
- `restore` reads every piece twice and needs disk space for the pieces and the file. After a kill or power loss, `.scitex-courier-…` may remain inside a piece folder or beside the restore target. The latter can contain readable text. Delete leftovers after the operation has stopped.

## Environment Variables

| Variable | Use |
| :--- | :--- |
| `SCITEX_DIR` | The SciTeX folder, by default `~/.scitex`. Only `dev skills install` uses it, to find where the pages go. |

<p align="center"><sub><b>Table 2.</b> The library itself reads no environment variable.</sub></p>

## SciTeX Ecosystem

```mermaid
flowchart LR
    F["any file"] -->|path| C["<b>scitex-courier</b>"]
    D["scitex-dev"] -.->|"shell completion, audit"| C
```

<p align="center"><sub><b>Figure 2.</b> The package stands alone. scitex-dev is optional.</sub></p>

## Part of SciTeX

`scitex-courier` is part of [**SciTeX**](https://scitex.ai).

>Four Freedoms for Scientific Research
>
>0. The freedom to **run** your research anywhere — your machine, your terms.
>1. The freedom to **study** how every step works — from raw data to final manuscript.
>2. The freedom to **redistribute** your workflows, not just your papers.
>3. The freedom to **modify** any module and share improvements with the community.
>
>AGPL-3.0 — because we believe research infrastructure deserves the same freedoms as the software it runs on.

License: [AGPL-3.0](LICENSE). Contributions need the [CLA](CLA.md); see [CONTRIBUTING.md](CONTRIBUTING.md).

---

<p align="center">
  <a href="https://scitex.ai" target="_blank"><img src="docs/scitex-icon-navy-inverted.png" alt="SciTeX" width="40"/></a>
</p>
