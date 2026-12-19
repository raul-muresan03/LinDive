"""X11 platform client: launches, xdotool input, wmctrl windows, screenshots."""

import base64
import shutil
import subprocess
from pathlib import Path


class X11Platform:
    """Executes actions on an X11 session using system tools, never a shell."""

    def __init__(self, log_path: Path | None = None) -> None:
        self._log_path = log_path or Path.home() / ".linedive" / "launched.log"

    def _run_checked(self, args: list[str], timeout: float = 15.0) -> str:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(f"command {args[0]} failed: {detail}")
        return result.stdout

    def launch(self, argv: tuple[str, ...]) -> str:
        """Start a program detached, with stdout/stderr redirected to a log file."""
        if not argv:
            raise RuntimeError("launch called with empty argv")
        resolved = shutil.which(argv[0])
        if resolved is None and Path(argv[0]).is_file():
            resolved = argv[0]
        if resolved is None:
            raise RuntimeError(f"unknown executable: {argv[0]}")
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        with self._log_path.open("ab") as log_handle:
            process = subprocess.Popen(
                [resolved, *argv[1:]],
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=log_handle,
                cwd=str(Path.home()),
                start_new_session=True,
            )
        return f"launched {argv[0]} pid={process.pid}"

    def click(self, x: int, y: int) -> str:
        """Click at pixel coordinates with xdotool."""
        self._run_checked(["xdotool", "click", str(x), str(y)])
        return f"clicked {x},{y}"

    def type_text(self, text: str) -> str:
        """Type text into the focused window with xdotool (no shell involved)."""
        self._run_checked(["xdotool", "type", "--clearmodifiers", "--delay", "1", "--", text])
        return f"typed {len(text)} chars"

    def focus(self, query: str) -> str:
        """Bring a window whose title contains query to the front with wmctrl."""
        self._run_checked(["wmctrl", "-a", query])
        return f"focused window matching: {query}"

    def windows(self) -> tuple[str, ...]:
        """List window titles with wmctrl."""
        output = self._run_checked(["wmctrl", "-l"])
        titles: list[str] = []
        for line in output.splitlines():
            parts = line.split(None, 3)
            if len(parts) == 4:
                titles.append(parts[3])
        return tuple(titles)

    def screenshot_b64(self) -> str | None:
        """Capture the root window as PNG (ImageMagick import, xwd fallback)."""
        try:
            result = subprocess.run(
                ["import", "-window", "root", "png:-"],
                capture_output=True,
                timeout=30,
                check=False,
            )
            if result.returncode == 0 and result.stdout.startswith(b"\x89PNG"):
                return base64.b64encode(result.stdout).decode("ascii")
            xwd = subprocess.run(
                ["xwd", "-root", "-silent"],
                capture_output=True,
                timeout=30,
                check=False,
            )
            if xwd.returncode == 0 and xwd.stdout:
                converted = subprocess.run(
                    ["convert", "xwd:-", "png:-"],
                    input=xwd.stdout,
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
                if converted.returncode == 0 and converted.stdout.startswith(b"\x89PNG"):
                    return base64.b64encode(converted.stdout).decode("ascii")
        except (OSError, subprocess.TimeoutExpired):
            return None
        return None
