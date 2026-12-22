"""Local JSONL trace log. No telemetry leaves the machine.

One TimingLog instance is one session. Every entry carries the session
id, a monotonic sequence number and an optional agent run id, so events
from concurrent or repeated runs can be told apart and replayed in
order. Entries are JSON objects, one per line. The file rotates once
to ``<name>.1`` when it grows past ``max_bytes``. Logging never crashes
the caller: write failures are swallowed.
"""

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

_RESERVED = frozenset({"ts", "seq", "session_id", "level", "event"})


class TimingLog:
    """Append-only JSONL trace with session ids, sequence and rotation."""

    def __init__(self, path: Path, max_bytes: int = 5_000_000) -> None:
        self._path = path
        self._max_bytes = max_bytes
        self._session_id = uuid.uuid4().hex
        self._seq = 0
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        """Path of the log file."""
        return self._path

    @property
    def session_id(self) -> str:
        """Id of this logging session, stable for the instance lifetime."""
        return self._session_id

    def record(self, event: str, data: dict[str, Any], level: str = "info") -> None:
        """Append one event. Never raises: a broken log must not break the app."""
        clean = {key: value for key, value in data.items() if key not in _RESERVED}
        with self._lock:
            self._seq += 1
            entry: dict[str, Any] = {
                "ts": time.time(),
                "seq": self._seq,
                "session_id": self._session_id,
                "level": level,
                "event": event,
                **clean,
            }
            line = json.dumps(entry, sort_keys=True, default=str) + "\n"
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._rotate_if_needed(len(line.encode("utf-8")))
                with self._path.open("a", encoding="utf-8") as handle:
                    handle.write(line)
            except OSError:
                pass

    def _rotate_if_needed(self, incoming_bytes: int) -> None:
        if self._max_bytes <= 0 or not self._path.exists():
            return
        if self._path.stat().st_size + incoming_bytes > self._max_bytes:
            Path(str(self._path) + ".1").write_bytes(self._path.read_bytes())
            self._path.unlink()


def summarize_trace(path: Path) -> str:
    """Render a trace file as compact human-readable lines, in file order."""
    lines: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        try:
            entry = json.loads(raw)
        except json.JSONDecodeError:
            lines.append(f"BADLINE {raw[:120]}")
            continue
        if not isinstance(entry, dict):
            lines.append(f"BADLINE {raw[:120]}")
            continue
        run_id = str(entry.get("run_id", "-"))[:8]
        session_id = str(entry.get("session_id", "-"))[:6]
        parts = [
            (
                f"#{entry.get('seq', '?')} ses={session_id} {entry.get('level', 'info')} "
                f"{entry.get('event', '?')} run={run_id}"
            )
        ]
        for key, value in entry.items():
            if key in _RESERVED or key == "run_id":
                continue
            parts.append(f"{key}={str(value)[:120]!r}")
        lines.append(" ".join(parts))
    return "\n".join(lines)
