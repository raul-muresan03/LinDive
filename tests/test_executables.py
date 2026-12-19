"""PATH collection tests."""

import os
from pathlib import Path

from linedive.core.executables import collect_executables


def test_collect_executables(tmp_path: Path) -> None:
    executable = tmp_path / "my-tool"
    executable.write_text("#!/bin/sh\n", encoding="utf-8")
    executable.chmod(0o755)
    plain = tmp_path / "notes.txt"
    plain.write_text("hello\n", encoding="utf-8")
    plain.chmod(0o644)
    assert collect_executables(str(tmp_path)) == ("my-tool",)
    assert os.sep == "/"
