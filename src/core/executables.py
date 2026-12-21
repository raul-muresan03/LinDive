"""Collect executable names from PATH and desktop apps for the model prompt."""

import os
import shlex
import shutil
from collections.abc import Sequence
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


DEFAULT_APP_DIRS: tuple[Path, ...] = (
    Path("/usr/local/share/applications"),
    Path("/usr/share/applications"),
    Path.home() / ".local" / "share" / "applications",
)


def _desktop_entry(path: Path) -> tuple[str, str] | None:
    """Return (name, executable token) from one .desktop file, or None."""
    name = ""
    exec_value = ""
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    in_entry = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            if in_entry:
                break
            in_entry = stripped == "[Desktop Entry]"
            continue
        if not in_entry:
            continue
        if stripped.startswith("Name="):
            name = stripped[5:].strip()
        elif stripped.startswith("Exec="):
            exec_value = stripped[5:].strip()
        elif stripped == "NoDisplay=true":
            return None
        elif stripped.startswith("Type=") and stripped[5:].strip() != "Application":
            return None
    if not name or not exec_value:
        return None
    try:
        tokens = shlex.split(exec_value)
    except ValueError:
        return None
    if tokens and tokens[0] == "env":
        tokens = [token for token in tokens[1:] if "=" not in token and not token.startswith("-")]
    if not tokens:
        return None
    command = tokens[0]
    printable = command if Path(command).is_absolute() else Path(command).name
    return name, printable


def collect_desktop_apps(
    directories: Sequence[Path] | None = None,
) -> tuple[str, ...]:
    """Return installed desktop apps as ``Name (executable)`` entries.

    This replaces the full PATH list in the prompt: dozens of entries
    instead of thousands of names, and every entry is an application
    that can actually be launched on this machine.
    """
    by_executable: dict[str, str] = {}
    for directory in directories or DEFAULT_APP_DIRS:
        try:
            entries = sorted(directory.glob("*.desktop"))
        except OSError:
            continue
        for entry in entries:
            parsed = _desktop_entry(entry)
            if parsed is None:
                continue
            name, executable = parsed
            if Path(executable).is_absolute():
                resolvable = Path(executable).is_file()
            else:
                resolvable = shutil.which(executable) is not None
            if resolvable:
                by_executable.setdefault(executable, name)
    return tuple(
        f"{name} ({executable})"
        for executable, name in sorted(by_executable.items(), key=lambda item: item[1].lower())
    )
