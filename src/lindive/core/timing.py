"""Local JSONL timing log. No telemetry leaves the machine."""

import json
import time
from pathlib import Path
from typing import Any


class TimingLog:
    """Append-only JSONL log of per-action phase timings."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        """Path of the log file."""
        return self._path

    def record(self, event: str, data: dict[str, Any]) -> None:
        """Append one event with epoch timestamp and monotonic duration."""
        entry: dict[str, Any] = {"ts": time.time(), "event": event, **data}
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
