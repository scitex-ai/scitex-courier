"""What happened, one JSON object on each line, in a file that cannot fill the disk."""

from __future__ import annotations

import fcntl
import json
import os
import time
from pathlib import Path


class Log:
    """Append events to ``path``. When it is over ``most`` bytes it becomes ``path.1``, and an older one is dropped."""

    def __init__(self, path, *, most=10 * 1024 * 1024):
        self._path, self._most = Path(path), most

    def write(self, event, **facts):
        line = json.dumps({"at": round(time.time(), 3), "event": event, **facts}) + "\n"
        with open(self._path.with_name(self._path.name + ".lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if self._path.exists() and self._path.stat().st_size + len(line) > self._most:
                os.replace(self._path, self._path.with_name(self._path.name + ".1"))
            with open(os.open(self._path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a", encoding="utf-8") as f:
                f.write(line)

    def last(self, count=100):
        """The newest events, the oldest of them first. A line torn by a power loss is left out."""
        events = []
        for path in (self._path.with_name(self._path.name + ".1"), self._path):
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-count:]
            except FileNotFoundError:
                continue
            for line in lines:
                try:
                    events.append(json.loads(line))
                except ValueError:
                    continue
        return events[-count:]
