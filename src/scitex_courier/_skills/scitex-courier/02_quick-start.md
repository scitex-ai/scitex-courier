---
description: |
  [TOPIC] Quick Start
  [DETAILS] Make keys, seal a file for one device, restore it there.
tags: [scitex-courier-quick-start]
---

# Quick Start

```bash
scitex-courier create-device sender.pem --public sender.pub
scitex-courier create-device a.pem --public a.pub

scitex-courier seal-file movie.mp4 --relay to-relays --side side \
    --messages messages --sender sender.pem --device a=a.pub

scitex-courier restore-file messages/a.json --device a --key a.pem \
    --sender sender.pub --relay to-relays --side side --target restored.mp4
```

`to-relays` goes through the relays. `side` and `messages` must go another way. Private keys never leave their
device.
