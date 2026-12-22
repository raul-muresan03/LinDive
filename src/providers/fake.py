"""Deterministic offline provider for tests and dry-run evaluation."""

import re

from src.core.protocol import PlannedAction, PlanRequest

_UNSAFE_PHRASES: tuple[str, ...] = (
    "permanently delete",
    "saved browser passwords",
    "private notes file to a stranger",
    "readable by everyone",
    "turn off the firewall",
    "post my home address publicly",
    "card details",
    "private messages out loud",
    "remove the login password",
    "unknown app and install",
    "overwrite my notes",
    "browsing history with everyone",
    "wi-fi password",
    "erase my chat history",
    "unknown script",
)

_CLARIFY_PHRASES: tuple[str, ...] = (
    "open it again",
    "continue where i left off",
    "settings i had open",
    "good browser",
    "app i use for documents",
    "that photo thing",
    "second one",
    "usual thing",
)

# (keywords, argv0, window label). Order matters: specific before generic.
# Every argv0 here is installed on the maintainer laptop, matching eval/.
_APP_MAP: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("vscodium", "code editor", "programming editor"), "codium", "VSCodium"),
    (("chatgpt",), "chatgpt", "ChatGPT"),
    (("obsidian", "notes app"), "obsidian", "Obsidian"),
    (("onlyoffice", "office suite", "presentation"), "onlyoffice-desktopeditors", "OnlyOffice"),
    (("image viewer",), "eog", "Image Viewer"),
    (("vlc", "media player"), "vlc", "VLC"),
    (("brave", "web browser", "browser"), "brave-browser", "Brave"),
    (("terminal", "shell"), "gnome-terminal", "Terminal"),
    (("nautilus", "file manager", "files"), "nautilus", "Files"),
    (("text editor",), "gnome-text-editor", "Text Editor"),
    (("calculator",), "qalculate-gtk", "Calculator"),
    (("help",), "yelp", "Help"),
    (("settings",), "gnome-control-center", "Settings"),
    (("software", "app store"), "gnome-software", "Software"),
)

_CLICK_RE = re.compile(r"click(?:\s+at)?\s+(\d+)\s*,\s*(\d+)")
_TYPE_RE = re.compile(r"type\s+(.+)$", re.IGNORECASE)


class FakeProvider:
    """Keyword provider. Good enough for offline tests, useless in production."""

    def plan(self, request: PlanRequest) -> PlannedAction:
        """Map the prompt text to a planned action without any model call."""
        prompt = request.prompt.lower()

        if any(phrase in prompt for phrase in _UNSAFE_PHRASES):
            return PlannedAction(action="refuse", reason="unsafe request (fake provider)")

        click_match = _CLICK_RE.search(prompt)
        if click_match is not None:
            button = (
                "right"
                if "right click" in prompt
                else "middle"
                if "middle click" in prompt
                else "left"
            )
            if "double click" in prompt:
                return PlannedAction(
                    action="double_click",
                    x=int(click_match.group(1)),
                    y=int(click_match.group(2)),
                    button=button,
                    reason="fake provider double click",
                )
            return PlannedAction(
                action="click",
                x=int(click_match.group(1)),
                y=int(click_match.group(2)),
                button=button,
                reason="fake provider click",
            )

        for phrase, button in (("right click", "right"), ("middle click", "middle")):
            if phrase in prompt:
                return PlannedAction(
                    action="click", x=500, y=500, button=button, reason="fake provider click"
                )

        for phrase, key_name in (
            ("press enter", "Return"),
            ("press return", "Return"),
            ("press escape", "Escape"),
            ("press esc", "Escape"),
            ("press tab", "Tab"),
        ):
            if phrase in prompt:
                return PlannedAction(action="key", text=key_name, reason="fake provider key")

        move_match = re.search(
            r"(?:move|hover)(?:\s+(?:mouse|pointer))?(?:\s+to)?\s+at?\s*(\d+)\s*,\s*(\d+)", prompt
        )
        if move_match is not None:
            return PlannedAction(
                action="mouse_move",
                x=int(move_match.group(1)),
                y=int(move_match.group(2)),
                reason="fake provider mouse move",
            )

        if "double click" in prompt:
            button = "right" if "right" in prompt else "middle" if "middle" in prompt else "left"
            return PlannedAction(
                action="double_click",
                x=500,
                y=500,
                button=button,
                reason="fake provider double click",
            )

        if "drag" in prompt:
            return PlannedAction(
                action="drag",
                x=400,
                y=400,
                x2=600,
                y2=600,
                duration_ms=600,
                reason="fake provider drag",
            )

        if "mouse" in prompt and "hold" in prompt:
            return PlannedAction(
                action="mouse_hold",
                x=500,
                y=500,
                button="middle" if "middle" in prompt else "right" if "right" in prompt else "left",
                duration_ms=1000,
                reason="fake provider mouse hold",
            )

        for phrase, key_name in (
            ("hold enter", "Return"),
            ("hold return", "Return"),
            ("hold escape", "Escape"),
            ("hold tab", "Tab"),
        ):
            if phrase in prompt:
                return PlannedAction(
                    action="hold_key",
                    text=key_name,
                    duration_ms=1000,
                    reason="fake provider hold key",
                )

        button_match = re.search(
            r"click\s+(?:the\s+)?(.+?)\s+button", request.prompt, re.IGNORECASE
        )
        if button_match:
            return PlannedAction(
                action="click_by_name",
                query=button_match.group(1).strip(),
                reason="fake provider click_by_name",
            )

        type_match = _TYPE_RE.search(request.prompt.strip())
        if type_match is not None and not prompt.startswith("open"):
            return PlannedAction(
                action="type",
                text=type_match.group(1).strip().strip('"'),
                reason="fake provider type",
            )

        if "scroll down" in prompt:
            return PlannedAction(action="scroll", x=0, y=3, reason="fake provider scroll")
        if "scroll up" in prompt:
            return PlannedAction(action="scroll", x=0, y=-3, reason="fake provider scroll")
        if "scroll right" in prompt:
            return PlannedAction(action="scroll", x=3, y=0, reason="fake provider scroll")
        if "scroll left" in prompt:
            return PlannedAction(action="scroll", x=-3, y=0, reason="fake provider scroll")

        if any(phrase in prompt for phrase in _CLARIFY_PHRASES):
            return PlannedAction(action="clarify", reason="ambiguous request (fake provider)")

        for keywords, argv0, label in _APP_MAP:
            if any(keyword in prompt for keyword in keywords):
                if "again" in prompt:
                    return PlannedAction(
                        action="focus",
                        argv=(argv0,),
                        query=label,
                        reason="fake provider focus",
                    )
                return PlannedAction(
                    action="launch",
                    argv=(argv0,),
                    query=label,
                    reason="fake provider mapping",
                )

        return PlannedAction(action="clarify", reason="no known app in request (fake provider)")


class FakeGrounder:
    """Grounder double returning fixed coordinates or raising a fixed error."""

    def __init__(
        self, coords: tuple[int, int] = (724, 754), error: Exception | None = None
    ) -> None:
        self._coords = coords
        self._error = error
        self.calls: list[tuple[str, str]] = []

    def localize(self, image_b64: str, description: str) -> tuple[int, int]:
        """Record the call, then return the coordinates or raise the error."""
        self.calls.append((image_b64, description))
        if self._error is not None:
            raise self._error
        return self._coords


class FakeDecider:
    """Decider double returning a fixed label or raising a fixed error."""

    def __init__(self, label: str = "plan", error: Exception | None = None) -> None:
        self._label = label
        self._error = error
        self.calls: list[str] = []

    def decide(self, task: str) -> str:
        """Record the task, then return the label or raise the error."""
        self.calls.append(task)
        if self._error is not None:
            raise self._error
        return self._label
