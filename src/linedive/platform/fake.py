"""In-memory platform for offline tests. Records calls, touches nothing."""

from collections.abc import Sequence


class FakePlatform:
    """Executor double that records every call."""

    def __init__(self, windows: Sequence[str] = (), image_b64: str | None = None) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.launched: list[tuple[str, ...]] = []
        self._windows: list[str] = list(windows)
        self._image_b64 = image_b64

    def launch(self, argv: tuple[str, ...]) -> str:
        """Record a launch and pretend a window appeared."""
        self.calls.append(("launch", argv))
        self.launched.append(argv)
        title = f"{argv[0]} window" if argv else "window"
        if title not in self._windows:
            self._windows.append(title)
        return f"launched {argv[0] if argv else ''}"

    def click(self, x: int, y: int) -> str:
        """Record a click."""
        self.calls.append(("click", x, y))
        return f"clicked {x},{y}"

    def type_text(self, text: str) -> str:
        """Record typed text."""
        self.calls.append(("type", text))
        return f"typed {len(text)} chars"

    def focus(self, query: str) -> str:
        """Focus a recorded window or raise, like wmctrl would."""
        self.calls.append(("focus", query))
        for title in self._windows:
            if query.lower() in title.lower():
                return f"focused {title}"
        raise RuntimeError(f"window not found: {query}")

    def windows(self) -> tuple[str, ...]:
        """Return the recorded window titles."""
        return tuple(self._windows)

    def screenshot_b64(self) -> str | None:
        """Return the configured fake screenshot, if any."""
        return self._image_b64
