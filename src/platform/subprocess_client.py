"""Brain-side client for a platform server process over stdio JSON lines."""

import json
import os
import select
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType
from typing import Any, BinaryIO, Self


class PlatformClientError(RuntimeError):
    """The platform process is gone, timed out, or speaking broken protocol."""


class SubprocessPlatformClient:
    """Executor facade over a spawned platform server (one per session)."""

    def __init__(
        self,
        command: Sequence[str] | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._command: tuple[str, ...] = (
            tuple(command) if command else (sys.executable, "-m", "src.platform.server")
        )
        self._timeout = timeout
        self._process: subprocess.Popen[bytes] | None = None
        self._next_id = 1
        self._broken = False
        self._started = False
        self._buffer = bytearray()
        self._stderr_handle: BinaryIO | None = None
        # The GUI thread may ask for marker/geometry while the worker is
        # blocked in confirm(); serialize the pipe so replies cannot cross.
        self._request_lock = threading.Lock()

    @property
    def broken(self) -> bool:
        """True once the session must end: crash, timeout, or protocol break."""
        return self._broken

    def __enter__(self) -> Self:
        """Enter the session context (spawn stays lazy until first request)."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the platform process at session end."""
        self.close()

    def close(self) -> None:
        """End the session by closing stdin and reaping the process."""
        process = self._process
        self._broken = True
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.close()
        except OSError:
            process.kill()
            self._close_stderr()
            return
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        self._close_stderr()

    def reopen(self) -> None:
        """Reset after close() so the next request spawns a fresh server.

        A still-running server is kept as-is: reopening is only for a
        closed or broken session (for example after an Esc cancel closed
        the persistent GUI executor).
        """
        with self._request_lock:
            if self._process is not None and self._process.poll() is None:
                return
            self._close_stderr()
            self._process = None
            self._next_id = 1
            self._broken = False
            self._started = False
            self._buffer = bytearray()

    def _close_stderr(self) -> None:
        if self._stderr_handle is not None:
            try:
                self._stderr_handle.close()
            except OSError:
                pass
            self._stderr_handle = None

    def launch(self, argv: tuple[str, ...]) -> str:
        """Request a launch from the platform process."""
        result = self._request("launch", {"argv": list(argv)})
        return self._expect_str(result, "launch")

    def click(self, x: int, y: int, button: str = "left") -> str:
        """Request a click from the platform process."""
        result = self._request("click", {"x": x, "y": y, "button": button})
        return self._expect_str(result, "click")

    def key(self, key: str) -> str:
        """Request a single key press from the platform process."""
        result = self._request("key", {"key": key})
        return self._expect_str(result, "key")

    def mouse_move(self, x: int, y: int) -> str:
        """Request a pointer move from the platform process."""
        result = self._request("mouse_move", {"x": x, "y": y})
        return self._expect_str(result, "mouse_move")

    def double_click(self, x: int, y: int, button: str = "left") -> str:
        """Request a double click from the platform process."""
        result = self._request("double_click", {"x": x, "y": y, "button": button})
        return self._expect_str(result, "double_click")

    def hold_key(self, key: str, duration_ms: int) -> str:
        """Request a key hold from the platform process."""
        result = self._request("hold_key", {"key": key, "duration_ms": duration_ms})
        return self._expect_str(result, "hold_key")

    def mouse_hold(self, x: int, y: int, button: str, duration_ms: int) -> str:
        """Request a mouse button hold from the platform process."""
        result = self._request(
            "mouse_hold", {"x": x, "y": y, "button": button, "duration_ms": duration_ms}
        )
        return self._expect_str(result, "mouse_hold")

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str, duration_ms: int) -> str:
        """Request a drag from the platform process."""
        result = self._request(
            "drag",
            {
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "button": button,
                "duration_ms": duration_ms,
            },
        )
        return self._expect_str(result, "drag")

    def click_by_name(self, name: str) -> str:
        """Request a by-name click from the platform process."""
        result = self._request("click_by_name", {"name": name})
        return self._expect_str(result, "click_by_name")

    def type_text(self, text: str) -> str:
        """Request typing from the platform process."""
        result = self._request("type", {"text": text})
        return self._expect_str(result, "type")

    def focus(self, query: str) -> str:
        """Request window focus from the platform process."""
        result = self._request("focus", {"query": query})
        return self._expect_str(result, "focus")

    def scroll(self, delta_x: int, delta_y: int) -> str:
        """Request a scroll from the platform process."""
        result = self._request("scroll", {"delta_x": delta_x, "delta_y": delta_y})
        return self._expect_str(result, "scroll")

    def hotkey(self, keys: tuple[str, ...]) -> str:
        """Request a hotkey from the platform process."""
        result = self._request("hotkey", {"keys": list(keys)})
        return self._expect_str(result, "hotkey")

    def windows(self) -> tuple[str, ...]:
        """Request the window title list from the platform process."""
        result = self._request("windows", {})
        if not isinstance(result, list) or not all(isinstance(item, str) for item in result):
            self._mark_broken()
            raise PlatformClientError("windows result is not a list of strings")
        return tuple(result)

    def screenshot_b64(self, monitor: int | None = None) -> str | None:
        """Request a screenshot from the platform process."""
        params: dict[str, Any] = {} if monitor is None else {"monitor": monitor}
        result = self._request("screenshot", params)
        if result is not None and not isinstance(result, str):
            self._mark_broken()
            raise PlatformClientError("screenshot result is not a string or null")
        return result

    def screen_size(self) -> tuple[int, int]:
        """Request the display size from the platform process."""
        result = self._request("screen_size", {})
        if (
            not isinstance(result, list)
            or len(result) != 2
            or not all(type(item) is int and item > 0 for item in result)
        ):
            self._mark_broken()
            raise PlatformClientError("screen_size result is not a pair of positive ints")
        return (result[0], result[1])

    def window_geometry(self) -> tuple[int, int, int, int]:
        """Request the captured-window geometry from the platform process."""
        result = self._request("window_geometry", {})
        if (
            not isinstance(result, list)
            or len(result) != 4
            or not all(type(item) is int for item in result)
            or result[2] <= 0
            or result[3] <= 0
        ):
            self._mark_broken()
            raise PlatformClientError("window_geometry result is not [x, y, w, h] ints")
        return (result[0], result[1], result[2], result[3])

    def _expect_str(self, result: Any, method: str) -> str:
        if not isinstance(result, str):
            self._mark_broken()
            raise PlatformClientError(f"{method} result is not a string")
        return result

    def _ensure_started(self) -> subprocess.Popen[bytes]:
        if self._broken:
            raise PlatformClientError("platform client session has ended")
        process = self._process
        if process is not None and process.poll() is None:
            return process
        if self._started:
            self._mark_broken()
            raise PlatformClientError("platform client exited unexpectedly")
        try:
            log_path = Path.home() / ".lindive" / "platform-server.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            self._stderr_handle = log_path.open("ab")
        except OSError:
            self._stderr_handle = None
        self._process = subprocess.Popen(
            list(self._command),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._stderr_handle or subprocess.DEVNULL,
        )
        self._started = True
        return self._process

    def _mark_broken(self) -> None:
        self._broken = True
        process = self._process
        if process is not None and process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass

    def _read_line(self, process: subprocess.Popen[bytes]) -> str:
        if process.stdout is None:
            self._mark_broken()
            raise PlatformClientError("platform client has no stdout")
        fd = process.stdout.fileno()
        deadline = time.monotonic() + self._timeout
        while b"\n" not in self._buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._mark_broken()
                raise PlatformClientError(
                    f"platform client timed out after {self._timeout:.0f} seconds"
                )
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                self._mark_broken()
                raise PlatformClientError("platform client closed stdout unexpectedly")
            self._buffer.extend(chunk)
        line, _, rest = bytes(self._buffer).partition(b"\n")
        self._buffer = bytearray(rest)
        return line.decode("utf-8").strip()

    def _request(self, method: str, params: dict[str, Any]) -> Any:
        with self._request_lock:
            return self._request_locked(method, params)

    def _request_locked(self, method: str, params: dict[str, Any]) -> Any:
        process = self._ensure_started()
        request_id = self._next_id
        self._next_id += 1
        payload = json.dumps({"v": 1, "id": request_id, "method": method, "params": params})
        try:
            if process.stdin is None:
                raise BrokenPipeError("platform client stdin is closed")
            process.stdin.write((payload + "\n").encode("utf-8"))
            process.stdin.flush()
        except OSError as exc:
            self._mark_broken()
            raise PlatformClientError(f"cannot write to platform client: {exc}") from exc

        raw = self._read_line(process)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            self._mark_broken()
            raise PlatformClientError(f"invalid response from platform client: {exc}") from exc
        if not isinstance(data, dict) or data.get("v") != 1 or data.get("id") != request_id:
            self._mark_broken()
            raise PlatformClientError("platform response envelope mismatch")
        if data.get("ok") is True:
            return data.get("result")
        if data.get("ok") is False:
            error = data.get("error")
            if isinstance(error, dict):
                raise RuntimeError(
                    f"{error.get('code', 'executor_error')}: {error.get('message', '')}"
                )
            raise RuntimeError("executor_error: unknown platform error")
        self._mark_broken()
        raise PlatformClientError("platform response is missing the ok flag")
