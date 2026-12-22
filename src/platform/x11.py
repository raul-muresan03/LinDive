"""X11 platform client: launches, xdotool input, wmctrl windows, screenshots."""

import base64
import re
import shutil
import subprocess
import time
from pathlib import Path

_LAUNCH_POLL_SECONDS = 5.0
_LAUNCH_POLL_INTERVAL = 0.25
_MAX_SCREENSHOT_DIMENSION = 1280


def _downscale_png(data: bytes) -> bytes:
    """Downscale a PNG to at most 1280px per side when convert is available."""
    if not data.startswith(b"\x89PNG"):
        return data
    try:
        result = subprocess.run(
            [
                "convert",
                "png:-",
                "-resize",
                f"{_MAX_SCREENSHOT_DIMENSION}x{_MAX_SCREENSHOT_DIMENSION}>",
                "png:-",
            ],
            input=data,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return data
    if result.returncode == 0 and result.stdout.startswith(b"\x89PNG"):
        return result.stdout
    return data


def _normalize(value: str) -> str:
    return "".join(char for char in value.lower() if char.isalnum())


_BUTTON_CODES: dict[str, str] = {"left": "1", "middle": "2", "right": "3"}

# The GUI window and its confirmation dialog are never a capture target:
# screenshots, geometry and clicks bind to the agent's target window even
# while the dialog holds focus.
_OWN_WINDOW_TITLES = frozenset({"LinDive", "Confirm execution"})


def _candidate_variants(candidate: str) -> list[str]:
    """Normalized name variants for matching: basename, minus a -stable suffix."""
    base = Path(candidate).name
    variants = [base]
    if base.endswith("-stable"):
        variants.append(base[: -len("-stable")])
    return [variant for variant in (_normalize(item) for item in variants) if variant]


class X11Platform:
    """Executes actions on an X11 session using system tools, never a shell."""

    def __init__(self, log_path: Path | None = None) -> None:
        self._log_path = log_path or Path.home() / ".lindive" / "launched.log"
        self._screen_size_cache: tuple[int, int] | None = None
        self._target_window_id: str | None = None

    def _run_checked(self, args: list[str], timeout: float = 15.0) -> str:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(f"command {args[0]} failed: {detail}")
        return result.stdout

    def _window_entries_with_ids(self) -> list[tuple[str, str, str]]:
        """(Window id, WM class, title) per window, wmctrl listing order."""
        # wmctrl can fail with BadWindow when a window closes mid-listing;
        # one retry rides out that race.
        last_error: RuntimeError | None = None
        for _attempt in range(2):
            try:
                output = self._run_checked(["wmctrl", "-x", "-l"])
            except RuntimeError as exc:
                last_error = exc
                continue
            entries: list[tuple[str, str, str]] = []
            for line in output.splitlines():
                parts = line.split(None, 4)
                if len(parts) == 5:
                    entries.append((parts[0], parts[2], parts[4]))
            return entries
        assert last_error is not None
        raise last_error

    def _window_entries(self) -> list[tuple[str, str]]:
        return [
            (wm_class, title) for _window_id, wm_class, title in self._window_entries_with_ids()
        ]

    def _window_id_for_title(self, title: str) -> str | None:
        """Window id whose title matches exactly, or None."""
        for window_id, _wm_class, entry_title in self._window_entries_with_ids():
            if entry_title == title:
                return window_id
        return None

    def _remember_target(self, title: str) -> None:
        """Bind later capture, geometry and clicks to this window by id."""
        try:
            window_id = self._window_id_for_title(title)
        except (RuntimeError, OSError):
            return
        if window_id is not None:
            self._target_window_id = window_id

    def _window_title(self, window_id: str) -> str:
        try:
            return self._run_checked(["xdotool", "getwindowname", window_id]).strip()
        except (RuntimeError, OSError):
            return ""

    def _capture_window_id(self) -> str | None:
        """Window id screenshots and geometry bind to for this session.

        The active window wins unless it is the GUI itself (which holds
        focus whenever the user pressed Run or the dialog is up). Next
        comes the window last launched/focused through this executor,
        then the topmost non-GUI window. The winner is latched as the
        target so a later focus change to the GUI cannot redirect the
        conversion or the click.
        """
        active = self._active_window_id()
        if active is not None:
            active_title = self._window_title(active)
            if active_title and active_title not in _OWN_WINDOW_TITLES:
                self._target_window_id = active
                return active
        if self._target_window_id is not None:
            return self._target_window_id
        try:
            entries = self._window_entries_with_ids()
        except (RuntimeError, OSError):
            return None
        for window_id, _wm_class, title in reversed(entries):
            if title not in _OWN_WINDOW_TITLES:
                self._target_window_id = window_id
                return window_id
        return None

    def _activate_window(self, window_id: str) -> None:
        """Raise a window and wait briefly until it holds X focus."""
        try:
            self._run_checked(["xdotool", "windowactivate", window_id])
        except (RuntimeError, OSError):
            return
        for _attempt in range(20):
            if self._active_window_id() == window_id:
                return
            time.sleep(0.05)

    def _find_window(self, candidate: str) -> str | None:
        variants = _candidate_variants(candidate)
        if not variants:
            return None
        entries = self._window_entries()
        for _wm_class, title in entries:
            if any(variant in _normalize(title) for variant in variants):
                return title
        for wm_class, title in entries:
            if any(variant in _normalize(wm_class) for variant in variants):
                return title
        return None

    def _focus_title(self, title: str) -> None:
        self._run_checked(["wmctrl", "-a", title])

    def _focus_existing(self, candidate: str) -> str | None:
        """Focus a matching window, retrying once if it vanished mid-focus."""
        for _attempt in range(2):
            title = self._find_window(candidate)
            if title is None:
                return None
            try:
                self._focus_title(title)
            except RuntimeError:
                continue
            self._remember_target(title)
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
        existing = self._focus_existing(argv[0])
        if existing is not None:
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
                self._remember_target(found)
                return f"launched {argv[0]} pid={process.pid} window: {found}"
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"launched {argv[0]} but no window appeared within "
                    f"{_LAUNCH_POLL_SECONDS:.0f} seconds"
                )
            time.sleep(_LAUNCH_POLL_INTERVAL)

    def click(self, x: int, y: int, button: str = "left") -> str:
        """Raise the capture window, then click with the named button."""
        if button not in _BUTTON_CODES:
            raise RuntimeError(f"unknown click button: {button}")
        target = self._capture_window_id()
        if target is not None:
            self._activate_window(target)
        self._run_checked(["xdotool", "mousemove", str(x), str(y), "click", _BUTTON_CODES[button]])
        return f"clicked {x},{y}"

    def mouse_move(self, x: int, y: int) -> str:
        """Move the pointer to pixel coordinates without clicking."""
        self._run_checked(["xdotool", "mousemove", str(x), str(y)])
        return f"moved {x},{y}"

    def double_click(self, x: int, y: int, button: str = "left") -> str:
        """Raise the capture window, then double-click with the named button."""
        if button not in _BUTTON_CODES:
            raise RuntimeError(f"unknown click button: {button}")
        target = self._capture_window_id()
        if target is not None:
            self._activate_window(target)
        self._run_checked(
            [
                "xdotool",
                "mousemove",
                str(x),
                str(y),
                "click",
                "--repeat",
                "2",
                _BUTTON_CODES[button],
            ]
        )
        return f"clicked {x},{y}"

    def mouse_hold(self, x: int, y: int, button: str, duration_ms: int) -> str:
        """Raise the capture window, hold a button down, then release it."""
        if button not in _BUTTON_CODES:
            raise RuntimeError(f"unknown click button: {button}")
        target = self._capture_window_id()
        if target is not None:
            self._activate_window(target)
        self._run_checked(["xdotool", "mousemove", str(x), str(y)])
        self._run_checked(["xdotool", "mousedown", _BUTTON_CODES[button]])
        try:
            time.sleep(duration_ms / 1000)
        finally:
            self._run_checked(["xdotool", "mouseup", _BUTTON_CODES[button]])
        return f"clicked {x},{y}"

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str, duration_ms: int) -> str:
        """Raise the capture window, drag with a held button, then release."""
        if button not in _BUTTON_CODES:
            raise RuntimeError(f"unknown click button: {button}")
        target = self._capture_window_id()
        if target is not None:
            self._activate_window(target)
        self._run_checked(["xdotool", "mousemove", str(x1), str(y1)])
        self._run_checked(["xdotool", "mousedown", _BUTTON_CODES[button]])
        try:
            steps = 10
            for index in range(1, steps + 1):
                move_x = round(x1 + (x2 - x1) * index / steps)
                move_y = round(y1 + (y2 - y1) * index / steps)
                self._run_checked(["xdotool", "mousemove", str(move_x), str(move_y)])
                time.sleep(duration_ms / steps / 1000)
        finally:
            self._run_checked(["xdotool", "mouseup", _BUTTON_CODES[button]])
        return f"dragged {x1},{y1}->{x2},{y2}"

    def click_by_name(self, name: str) -> str:
        """Click an accessible element by name via the system-python helper."""
        helper = Path(__file__).parent / "atspi_click.py"
        output = self._run_checked(["/usr/bin/python3", str(helper), name]).strip()
        return output or f"clicked element: {name}"

    def type_text(self, text: str) -> str:
        """Raise the capture window, then type into it with xdotool."""
        target = self._capture_window_id()
        if target is not None:
            self._activate_window(target)
        self._run_checked(["xdotool", "type", "--clearmodifiers", "--delay", "1", "--", text])
        return f"typed {len(text)} chars"

    def key(self, key: str) -> str:
        """Raise the capture window, then press a single key with xdotool."""
        target = self._capture_window_id()
        if target is not None:
            self._activate_window(target)
        self._run_checked(["xdotool", "key", "--clearmodifiers", "--", key])
        return f"pressed {key}"

    def hold_key(self, key: str, duration_ms: int) -> str:
        """Raise the capture window, hold a key down, then release it."""
        target = self._capture_window_id()
        if target is not None:
            self._activate_window(target)
        self._run_checked(["xdotool", "keydown", "--", key])
        try:
            time.sleep(duration_ms / 1000)
        finally:
            self._run_checked(["xdotool", "keyup", "--", key])
        return f"pressed {key}"

    def focus(self, query: str) -> str:
        """Bring a matching window to the front: title or class match, then wmctrl."""
        title = self._focus_existing(query)
        if title is not None:
            return f"focused window: {title}"
        self._run_checked(["wmctrl", "-a", query])
        found = self._find_window(query)
        if found is not None:
            self._remember_target(found)
        return f"focused window matching: {query}"

    def scroll(self, delta_x: int, delta_y: int) -> str:
        """Raise the capture window, park the pointer at its center, scroll."""
        target = self._capture_window_id()
        if target is not None:
            self._activate_window(target)
            win_x, win_y, win_w, win_h = self.window_geometry()
            self._run_checked(
                ["xdotool", "mousemove", str(win_x + win_w // 2), str(win_y + win_h // 2)]
            )
        for delta, down_code, up_code in ((delta_y, 5, 4), (delta_x, 7, 6)):
            if delta == 0:
                continue
            code = down_code if delta > 0 else up_code
            # Separated press/release ticks: the instant press+release of
            # `xdotool click` is dropped as a wheel event by Chromium.
            for _tick in range(min(abs(delta), 50)):
                self._run_checked(["xdotool", "mousedown", str(code)])
                time.sleep(0.05)
                self._run_checked(["xdotool", "mouseup", str(code)])
        return f"scrolled {delta_x},{delta_y}"

    def hotkey(self, keys: tuple[str, ...]) -> str:
        """Raise the capture window, then press a key chord with xdotool."""
        target = self._capture_window_id()
        if target is not None:
            self._activate_window(target)
        joined = "+".join(keys)
        self._run_checked(["xdotool", "key", "--clearmodifiers", "--", joined])
        return f"hotkey {joined}"

    def windows(self) -> tuple[str, ...]:
        """List window titles with wmctrl."""
        return tuple(title for _wm_class, title in self._window_entries())

    def screen_size(self) -> tuple[int, int]:
        """Return the display size in pixels via xdotool, cached."""
        if self._screen_size_cache is not None:
            return self._screen_size_cache
        output = self._run_checked(["xdotool", "getdisplaygeometry"])
        parts = output.split()
        if len(parts) != 2:
            raise RuntimeError(f"unexpected display geometry: {output!r}")
        self._screen_size_cache = (int(parts[0]), int(parts[1]))
        return self._screen_size_cache

    def window_geometry(self) -> tuple[int, int, int, int]:
        """Return the capture window geometry (x, y, width, height).

        Screenshots capture the client area, so the origin must be the
        client's absolute position. xdotool and wmctrl report a position
        offset by the frame extents (observed +14,+49 on Qalculate, which
        shifted vision clicks one button row down); xwininfo reports the
        true client origin. Fall back to xdotool when xwininfo is absent.
        """
        capture_id = self._capture_window_id()
        if capture_id is None:
            width, height = self.screen_size()
            return (0, 0, width, height)
        if self._active_window_id() != capture_id:
            # Raise the target first so a following glide or click lands
            # on it instead of the covering GUI window.
            self._activate_window(capture_id)
        try:
            info = self._run_checked(["xwininfo", "-id", capture_id])
            abs_x = re.search(r"Absolute upper-left X:\s*(-?\d+)", info)
            abs_y = re.search(r"Absolute upper-left Y:\s*(-?\d+)", info)
            width_match = re.search(r"^\s*Width:\s*(\d+)", info, re.MULTILINE)
            height_match = re.search(r"^\s*Height:\s*(\d+)", info, re.MULTILINE)
            if abs_x and abs_y and width_match and height_match:
                return (
                    int(abs_x.group(1)),
                    int(abs_y.group(1)),
                    int(width_match.group(1)),
                    int(height_match.group(1)),
                )
        except (OSError, RuntimeError):
            pass
        output = self._run_checked(["xdotool", "getwindowgeometry", capture_id])
        position = re.search(r"Position: (\d+),(\d+)", output)
        geometry = re.search(r"Geometry: (\d+)x(\d+)", output)
        if not position or not geometry:
            raise RuntimeError(f"unexpected window geometry: {output!r}")
        return (
            int(position.group(1)),
            int(position.group(2)),
            int(geometry.group(1)),
            int(geometry.group(2)),
        )

    def _active_window_id(self) -> str | None:
        try:
            output = self._run_checked(["xdotool", "getactivewindow"]).strip()
        except RuntimeError:
            return None
        return output if output.isdigit() else None

    def _monitors(self) -> list[tuple[int, int, int, int]]:
        """Connected outputs from xrandr as (width, height, x, y), in order."""
        output = self._run_checked(["xrandr", "--current"])
        monitors: list[tuple[int, int, int, int]] = []
        for line in output.splitlines():
            if " connected" not in line:
                continue
            match = re.search(r"(\d+)x(\d+)\+(\d+)\+(\d+)", line)
            if match:
                monitors.append(tuple(int(part) for part in match.groups()))  # type: ignore[arg-type]
        return monitors

    def screenshot_b64(self, monitor: int | None = None) -> str | None:
        """Capture the capture window or a monitor index as PNG, downscaled."""
        import_args: list[str]
        if monitor is not None:
            monitors = self._monitors()
            if not 0 <= monitor < len(monitors):
                raise RuntimeError(f"monitor {monitor} not found ({len(monitors)} available)")
            width, height, offset_x, offset_y = monitors[monitor]
            import_args = [
                "import",
                "-window",
                "root",
                "-crop",
                f"{width}x{height}+{offset_x}+{offset_y}",
                "+repage",
                "png:-",
            ]
            active = None
        else:
            active = self._capture_window_id()
            import_args = ["import", "-window", active or "root", "png:-"]
        try:
            result = subprocess.run(
                import_args,
                capture_output=True,
                timeout=30,
                check=False,
            )
            if result.returncode == 0 and result.stdout.startswith(b"\x89PNG"):
                return base64.b64encode(_downscale_png(result.stdout)).decode("ascii")
            xwd_args = ["xwd", "-silent"] + (["-id", active] if active else ["-root"])
            xwd = subprocess.run(
                xwd_args,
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
                    return base64.b64encode(_downscale_png(converted.stdout)).decode("ascii")
        except (OSError, subprocess.TimeoutExpired):
            return None
        return None
