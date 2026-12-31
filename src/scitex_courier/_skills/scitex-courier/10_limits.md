---
description: |
  [TOPIC] Limits
  [DETAILS] What scitex-courier does not do; read this before you recommend it.
tags: [scitex-courier-limits]
---

# Limits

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
- `restore` reads every piece twice and needs disk space for the pieces and the file. After a kill or a power loss, a file or folder `.scitex-courier-…` can stay beside your folders; during `restore` it can hold readable text. Delete it.
