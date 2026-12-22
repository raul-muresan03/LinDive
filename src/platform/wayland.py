"""Wayland (wlroots-oriented) platform client: sway/wlrctl, grim, ydotool, wtype."""

import base64
import json
import shutil
import subprocess
import time
from pathlib import Path

from src.platform.x11 import _downscale_png, _normalize

_LAUNCH_POLL_SECONDS = 5.0
_LAUNCH_POLL_INTERVAL = 0.25
_MAX_SCROLL_REPEAT = 50
_DEFAULT_SCREEN_SIZE: tuple[int, int] = (1920, 1080)


def _collect_window_names(node: object, names: list[str]) -> None:
    """Collect names of sway tree nodes that hold a window (app_id/window set)."""
    if isinstance(node, dict):
        name = node.get("name")
        if (
            isinstance(name, str)
            and name
            and (node.get("app_id") or node.get("window") is not None)
        ):
            names.append(name)
        for child in node.values():
            _collect_window_names(child, names)
    elif isinstance(node, list):
        for item in node:
            _collect_window_names(item, names)


def _parse_wlrctl_windows(output: str) -> tuple[str, ...]:
    # Best effort: wlrctl listing format varies by version/compositor. Lines
    # may carry a leading focus marker and an id token; strip both, keep rest.
    titles: list[str] = []
    for line in output.splitlines():
        stripped = line.strip()
        while stripped and stripped[0] in "*•-":
            stripped = stripped[1:].strip()
        if not stripped:
            continue
        parts = stripped.split(None, 1)
        if len(parts) == 2 and (parts[0].startswith("0x") or parts[0].isdigit()):
            stripped = parts[1].strip()
            while stripped and stripped[0] in ":-":
                stripped = stripped[1:].strip()
        if stripped:
            titles.append(stripped)
    return tuple(titles)


class WaylandPlatform:
    """Executes actions on a wlroots Wayland session using system tools, never a shell.

    Best effort: tool availability and output formats vary by compositor
    (swaymsg/wlrctl for windows and focus, grim for screenshots, ydotool and
    wtype for input injection).
    """

    def __init__(self, log_path: Path | None = None) -> None:
        self._log_path = log_path or Path.home() / ".lindive" / "launched.log"
        self._last_screenshot_size: tuple[int, int] | None = None

    def _run_checked(self, args: list[str], timeout: float = 15.0) -> str:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(f"command {args[0]} failed: {detail}")
        return result.stdout

    def _find_window(self, candidate: str) -> str | None:
        normalized = _normalize(candidate)
        if not normalized:
            return None
        for title in self.windows():
            if normalized in _normalize(title):
                return title
        return None

    def launch(self, argv: tuple[str, ...]) -> str:
        """Focus an existing matching window, or start the program detached.

        After a real start, poll for the new window for up to 5 seconds.
        No window in that budget is an executor failure, which feeds the
        brain correction loop instead of a false success.
        """
        if not argv:
            raise RuntimeError("launch called with empty argv")
        existing = self._find_window(argv[0])
        if existing is not None:
            self.focus(existing)
            return f"focused existing window: {existing}"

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

        deadline = time.monotonic() + _LAUNCH_POLL_SECONDS
        while True:
            found = self._find_window(argv[0])
            if found is not None:
                return f"launched {argv[0]} pid={process.pid} window: {found}"
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"launched {argv[0]} but no window appeared within "
                    f"{_LAUNCH_POLL_SECONDS:.0f} seconds"
                )
            time.sleep(_LAUNCH_POLL_INTERVAL)

    def click(self, x: int, y: int, button: str = "left") -> str:
        """Click at pixel coordinates with ydotool (absolute move)."""
        codes = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}
        if button not in codes:
            raise RuntimeError(f"unknown click button: {button}")
        self._run_checked(["ydotool", "mousemove", "--absolute", str(x), str(y)])
        self._run_checked(["ydotool", "click", codes[button]])
        return f"clicked {x},{y}"

    def mouse_move(self, x: int, y: int) -> str:
        """Move the pointer to absolute pixel coordinates with ydotool."""
        self._run_checked(["ydotool", "mousemove", "--absolute", str(x), str(y)])
        return f"moved {x},{y}"

    def double_click(self, x: int, y: int, button: str = "left") -> str:
        """Double-click at pixel coordinates with ydotool."""
        codes = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}
        if button not in codes:
            raise RuntimeError(f"unknown click button: {button}")
        self._run_checked(["ydotool", "mousemove", "--absolute", str(x), str(y)])
        self._run_checked(["ydotool", "click", codes[button], codes[button]])
        return f"clicked {x},{y}"

    def mouse_hold(self, x: int, y: int, button: str, duration_ms: int) -> str:
        """Button holds need separate down/up calls ydotool does not expose."""
        raise RuntimeError("mouse hold is not supported on this platform yet")

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str, duration_ms: int) -> str:
        """Dragging needs a held button; ydotool exposes no separate down/up."""
        raise RuntimeError("drag is not supported on this platform yet")

    def click_by_name(self, name: str) -> str:
        """AT-SPI is an X11/Wayland session-bus service; not wired for wlroots yet."""
        raise RuntimeError(f"click_by_name is not supported on this platform yet: {name}")

    def type_text(self, text: str) -> str:
        """Type text into the focused window with wtype (no shell involved)."""
        self._run_checked(["wtype", "--", text])
        return f"typed {len(text)} chars"

    def scroll(self, delta_x: int, delta_y: int) -> str:
        """Scroll with ydotool wheel codes: up 64, down 65, left 66, right 67.

        One click call per axis, y first, repeated min(abs(delta), 50) times.
        """
        if delta_y != 0:
            code = "65" if delta_y > 0 else "64"
            count = min(abs(delta_y), _MAX_SCROLL_REPEAT)
            self._run_checked(["ydotool", "click", *([code] * count)])
        if delta_x != 0:
            code = "67" if delta_x > 0 else "66"
            count = min(abs(delta_x), _MAX_SCROLL_REPEAT)
            self._run_checked(["ydotool", "click", *([code] * count)])
        return f"scrolled {delta_x},{delta_y}"

    def key(self, key: str) -> str:
        """Press a single key with ydotool."""
        self._run_checked(["ydotool", "key", key])
        return f"pressed {key}"

    def hold_key(self, key: str, duration_ms: int) -> str:
        """Hold a single key down with ydotool keydown/keyup, then release."""
        self._run_checked(["ydotool", "key", f"keydown:{key}"])
        try:
            time.sleep(duration_ms / 1000)
        finally:
            self._run_checked(["ydotool", "key", f"keyup:{key}"])
        return f"pressed {key}"

    def hotkey(self, keys: tuple[str, ...]) -> str:
        """Press a key combination with ydotool, e.g. ("ctrl", "s")."""
        combo = "+".join(keys)
        self._run_checked(["ydotool", "key", combo])
        return f"pressed {combo}"

    def focus(self, query: str) -> str:
        """Bring a window to the front: swaymsg title criteria, else wlrctl."""
        escaped = query.replace("\\", "\\\\").replace('"', '\\"')
        try:
            self._run_checked(["swaymsg", f'[title="{escaped}"] focus'])
        except (RuntimeError, OSError, subprocess.TimeoutExpired):
            try:
                self._run_checked(["wlrctl", "window", "focus", query])
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                raise RuntimeError(f"focus failed for {query!r}: {exc}") from exc
        return f"focused window: {query}"

    def windows(self) -> tuple[str, ...]:
        """List window titles: swaymsg get_tree JSON, wlrctl fallback."""
        try:
            tree = json.loads(self._run_checked(["swaymsg", "-t", "get_tree"]))
        except (RuntimeError, OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            try:
                return _parse_wlrctl_windows(self._run_checked(["wlrctl", "window", "list"]))
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                raise RuntimeError("swaymsg and wlrctl both unavailable for windows()") from exc
        names: list[str] = []
        _collect_window_names(tree, names)
        return tuple(names)

    def screenshot_b64(self, monitor: int | None = None) -> str | None:
        """Capture the screen as PNG with grim; cache its IHDR size.

        The monitor argument is accepted for protocol compatibility;
        grim captures the whole output set, so it is not applied yet.
        """
        try:
            result = subprocess.run(["grim", "-"], capture_output=True, timeout=30, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode == 0 and result.stdout.startswith(b"\x89PNG"):
            if len(result.stdout) >= 24:
                width = int.from_bytes(result.stdout[16:20], "big")
                height = int.from_bytes(result.stdout[20:24], "big")
                self._last_screenshot_size = (width, height)
            return base64.b64encode(_downscale_png(result.stdout)).decode("ascii")
        return None

    def screen_size(self) -> tuple[int, int]:
        """Return the last screenshot size, or a 1920x1080 default."""
        return self._last_screenshot_size or _DEFAULT_SCREEN_SIZE

    def window_geometry(self) -> tuple[int, int, int, int]:
        """Grim captures the whole output set, so the frame is the screen."""
        return (0, 0, *self.screen_size())
