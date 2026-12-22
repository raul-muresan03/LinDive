"""In-memory platform for offline tests. Records calls, touches nothing."""

from collections.abc import Sequence
from pathlib import Path


def _normalize(value: str) -> str:
    return "".join(char for char in value.lower() if char.isalnum())


class FakePlatform:
    """Executor double that records every call."""

    def __init__(
        self,
        windows: Sequence[str] = (),
        image_b64: str | None = None,
        screen_size: tuple[int, int] = (1000, 1000),
    ) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.launched: list[tuple[str, ...]] = []
        self._windows: list[str] = list(windows)
        self._image_b64 = image_b64
        self._screen_size = screen_size

    def _find_window(self, candidate: str) -> str | None:
        base = Path(candidate).name
        variants = [base]
        if base.endswith("-stable"):
            variants.append(base[: -len("-stable")])
        normalized_variants = [_normalize(variant) for variant in variants]
        if not any(normalized_variants):
            return None
        for title in self._windows:
            if any(variant in _normalize(title) for variant in normalized_variants if variant):
                return title
        return None

    def launch(self, argv: tuple[str, ...]) -> str:
        """Focus an existing matching window, or record a launch."""
        self.calls.append(("launch", argv))
        if not argv:
            raise RuntimeError("launch called with empty argv")
        existing = self._find_window(argv[0])
        if existing is not None:
            return f"focused existing window: {existing}"
        self.launched.append(argv)
        title = f"{argv[0]} window"
        if title not in self._windows:
            self._windows.append(title)
        return f"launched {argv[0]}"

    def click(self, x: int, y: int, button: str = "left") -> str:
        """Record a click."""
        self.calls.append(("click", x, y, button))
        return f"clicked {x},{y}"

    def key(self, key: str) -> str:
        """Record a single key press."""
        self.calls.append(("key", key))
        return f"pressed {key}"

    def mouse_move(self, x: int, y: int) -> str:
        """Record a pointer move."""
        self.calls.append(("mouse_move", x, y))
        return f"moved {x},{y}"

    def double_click(self, x: int, y: int, button: str = "left") -> str:
        """Record a double click."""
        self.calls.append(("double_click", x, y, button))
        return f"clicked {x},{y}"

    def hold_key(self, key: str, duration_ms: int) -> str:
        """Record a key hold."""
        self.calls.append(("hold_key", key, duration_ms))
        return f"pressed {key}"

    def mouse_hold(self, x: int, y: int, button: str, duration_ms: int) -> str:
        """Record a mouse button hold."""
        self.calls.append(("mouse_hold", x, y, button, duration_ms))
        return f"clicked {x},{y}"

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str, duration_ms: int) -> str:
        """Record a drag."""
        self.calls.append(("drag", x1, y1, x2, y2, button, duration_ms))
        return f"dragged {x1},{y1}->{x2},{y2}"

    def click_by_name(self, name: str) -> str:
        """Click the first recorded window whose title matches the name."""
        self.calls.append(("click_by_name", (name,)))
        normalized = _normalize(name)
        for title in self._windows:
            if normalized and normalized in _normalize(title):
                return f"clicked element: {name} in {title}"
        raise RuntimeError(f"element not found: {name}")

    def type_text(self, text: str) -> str:
        """Record typed text."""
        self.calls.append(("type", text))
        return f"typed {len(text)} chars"

    def focus(self, query: str) -> str:
        """Focus a recorded window or raise, like wmctrl would."""
        self.calls.append(("focus", query))
        found = self._find_window(query)
        if found is not None:
            return f"focused {found}"
        raise RuntimeError(f"window not found: {query}")

    def scroll(self, delta_x: int, delta_y: int) -> str:
        """Record a scroll."""
        self.calls.append(("scroll", delta_x, delta_y))
        return f"scrolled {delta_x},{delta_y}"

    def hotkey(self, keys: tuple[str, ...]) -> str:
        """Record a hotkey."""
        self.calls.append(("hotkey", keys))
        return f"hotkey {'+'.join(keys)}"

    def windows(self) -> tuple[str, ...]:
        """Return the recorded window titles."""
        return tuple(self._windows)

    def screenshot_b64(self, monitor: int | None = None) -> str | None:
        """Return the configured fake screenshot, if any."""
        return self._image_b64

    def screen_size(self) -> tuple[int, int]:
        """Return the configured fake screen size."""
        return self._screen_size

    def window_geometry(self) -> tuple[int, int, int, int]:
        """Return the fake captured-window geometry (the whole fake screen)."""
        return (0, 0, *self._screen_size)
