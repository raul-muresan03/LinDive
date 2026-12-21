"""Collect executable names from PATH for the model prompt."""

import os
from pathlib import Path


def collect_executables(path_value: str | None = None) -> tuple[str, ...]:
    """Return the sorted, deduplicated executable names found in PATH.

    The full list is intentional for this iteration: the model picks its
    argv from what actually exists on this machine.
    """
    raw_path = os.environ.get("PATH", "") if path_value is None else path_value
    names: set[str] = set()
    for directory_entry in raw_path.split(os.pathsep):
        if not directory_entry:
            continue
        directory = Path(directory_entry)
        try:
            entries = list(directory.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_file() and os.access(entry, os.X_OK):
                names.add(entry.name)
    return tuple(sorted(names))
