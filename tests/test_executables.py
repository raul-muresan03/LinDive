"""PATH and desktop-app catalog collection tests."""

import os
from pathlib import Path

from src.core.executables import collect_desktop_apps, collect_executables


def test_collect_executables(tmp_path: Path) -> None:
    executable = tmp_path / "my-tool"
    executable.write_text("#!/bin/sh\n", encoding="utf-8")
    executable.chmod(0o755)
    plain = tmp_path / "notes.txt"
    plain.write_text("hello\n", encoding="utf-8")
    plain.chmod(0o644)
    assert collect_executables(str(tmp_path)) == ("my-tool",)
    assert os.sep == "/"


def test_collect_desktop_apps(tmp_path: Path) -> None:
    (tmp_path / "brave.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Brave Web Browser\nExec=sh -c brave\n",
        encoding="utf-8",
    )
    (tmp_path / "hidden.desktop").write_text(
        "[Desktop Entry]\nName=Hidden\nExec=sh\nNoDisplay=true\n",
        encoding="utf-8",
    )
    (tmp_path / "missing.desktop").write_text(
        "[Desktop Entry]\nName=Missing App\nExec=no-such-binary-lindive-test\n",
        encoding="utf-8",
    )
    assert collect_desktop_apps([tmp_path]) == ("sh (Brave Web Browser)",)
