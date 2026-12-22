"""Minimal MCP stdio JSON-RPC server exposing the platform executor as tools."""

import json
import sys
from typing import Protocol, TextIO

from src.core.protocol import CLICK_BUTTONS, PlannedAction, normalize_key
from src.core.safety import check_action
from src.platform.x11 import X11Platform

_PROTOCOL_VERSION = "2024-11-05"
_SERVER_INFO: dict[str, str] = {"name": "lindive", "version": "0.1.0"}


class PlatformExecutor(Protocol):
    """Duck-typed platform surface exposed over MCP."""

    def launch(self, argv: tuple[str, ...]) -> str:
        """Launch a program detached and return an observation string."""
        ...

    def click(self, x: int, y: int, button: str = "left") -> str:
        """Click at absolute pixel coordinates and return an observation string."""
        ...

    def key(self, key: str) -> str:
        """Press a single named key and return an observation string."""
        ...

    def mouse_move(self, x: int, y: int) -> str:
        """Move the pointer to absolute pixel coordinates."""
        ...

    def double_click(self, x: int, y: int, button: str = "left") -> str:
        """Double-click at absolute pixel coordinates."""
        ...

    def hold_key(self, key: str, duration_ms: int) -> str:
        """Hold a single key down for a duration, then release it."""
        ...

    def mouse_hold(self, x: int, y: int, button: str, duration_ms: int) -> str:
        """Hold a mouse button down at absolute pixel coordinates, then release."""
        ...

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str, duration_ms: int) -> str:
        """Drag with a held button from the first to the second pixel point."""
        ...

    def type_text(self, text: str) -> str:
        """Type text into the focused window and return an observation string."""
        ...

    def focus(self, query: str) -> str:
        """Focus a window matching query and return an observation string."""
        ...

    def windows(self) -> tuple[str, ...]:
        """List open window titles."""
        ...

    def screenshot_b64(self, monitor: int | None = None) -> str | None:
        """Return a base64 PNG screenshot, or None when unavailable."""
        ...

    def screen_size(self) -> tuple[int, int]:
        """Return the screen size in pixels."""
        ...

    def window_geometry(self) -> tuple[int, int, int, int]:
        """Return the captured window geometry (x, y, width, height)."""
        ...

    def scroll(self, delta_x: int, delta_y: int) -> str:
        """Scroll by delta pixels and return an observation string."""
        ...

    def hotkey(self, keys: tuple[str, ...]) -> str:
        """Press a key combination and return an observation string."""
        ...


def _schema(properties: dict[str, object], required: list[str]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def _string_list_schema(description: str) -> dict[str, object]:
    return {"type": "array", "items": {"type": "string"}, "description": description}


_TOOLS: list[dict[str, object]] = [
    {
        "name": "windows",
        "description": "List open window titles.",
        "inputSchema": _schema({}, []),
    },
    {
        "name": "screenshot",
        "description": "Capture a PNG screenshot of the active window, or of a monitor index if given.",
        "inputSchema": _schema(
            {"monitor": {"type": "integer", "description": "Optional 0-based monitor index."}},
            [],
        ),
    },
    {
        "name": "launch",
        "description": "Launch a program detached by argv, e.g. ['brave-browser'].",
        "inputSchema": _schema(
            {"argv": _string_list_schema("Program and arguments, argv[0] first.")},
            ["argv"],
        ),
    },
    {
        "name": "click",
        "description": "Click at relative coordinates x and y, integers from 0 to 1000 across the screen width and height.",
        "inputSchema": _schema(
            {
                "x": {"type": "integer", "description": "Relative x from 0 to 1000."},
                "y": {"type": "integer", "description": "Relative y from 0 to 1000."},
                "button": {
                    "type": "string",
                    "enum": ["left", "right", "middle"],
                    "description": "Mouse button, default left.",
                },
            },
            ["x", "y"],
        ),
    },
    {
        "name": "type",
        "description": "Type text into the focused window.",
        "inputSchema": _schema(
            {"text": {"type": "string", "description": "Text to type."}},
            ["text"],
        ),
    },
    {
        "name": "focus",
        "description": "Bring an existing window matching query to the front.",
        "inputSchema": _schema(
            {"query": {"type": "string", "description": "Window title or class text."}},
            ["query"],
        ),
    },
    {
        "name": "scroll",
        "description": "Scroll by delta_x and delta_y pixels.",
        "inputSchema": _schema(
            {
                "delta_x": {"type": "integer"},
                "delta_y": {"type": "integer"},
            },
            ["delta_x", "delta_y"],
        ),
    },
    {
        "name": "hotkey",
        "description": "Press a key combination, e.g. ['ctrl', 'c'].",
        "inputSchema": _schema(
            {"keys": _string_list_schema("Keys pressed together.")},
            ["keys"],
        ),
    },
    {
        "name": "key",
        "description": "Press a single key by name, e.g. Return, Escape, Tab, F5, Page_Down.",
        "inputSchema": _schema(
            {"key": {"type": "string", "description": "Single key name to press."}},
            ["key"],
        ),
    },
    {
        "name": "mouse_move",
        "description": "Move the pointer to relative coordinates x and y (0 to 1000), without clicking.",
        "inputSchema": _schema(
            {
                "x": {"type": "integer", "description": "Relative x from 0 to 1000."},
                "y": {"type": "integer", "description": "Relative y from 0 to 1000."},
            },
            ["x", "y"],
        ),
    },
    {
        "name": "double_click",
        "description": "Double-click at relative coordinates x and y (0 to 1000).",
        "inputSchema": _schema(
            {
                "x": {"type": "integer", "description": "Relative x from 0 to 1000."},
                "y": {"type": "integer", "description": "Relative y from 0 to 1000."},
                "button": {
                    "type": "string",
                    "enum": ["left", "right", "middle"],
                    "description": "Mouse button, default left.",
                },
            },
            ["x", "y"],
        ),
    },
    {
        "name": "hold_key",
        "description": "Hold a single key down for duration_ms milliseconds, then release it.",
        "inputSchema": _schema(
            {
                "key": {"type": "string", "description": "Single key name to hold."},
                "duration_ms": {"type": "integer", "description": "Hold duration, default 500."},
            },
            ["key"],
        ),
    },
    {
        "name": "mouse_hold",
        "description": "Press a mouse button at relative x and y (0 to 1000), hold for duration_ms, release.",
        "inputSchema": _schema(
            {
                "x": {"type": "integer", "description": "Relative x from 0 to 1000."},
                "y": {"type": "integer", "description": "Relative y from 0 to 1000."},
                "button": {
                    "type": "string",
                    "enum": ["left", "right", "middle"],
                    "description": "Mouse button, default left.",
                },
                "duration_ms": {"type": "integer", "description": "Hold duration, default 500."},
            },
            ["x", "y"],
        ),
    },
    {
        "name": "drag",
        "description": "Drag with a held mouse button from relative (x, y) to (x2, y2), each 0 to 1000.",
        "inputSchema": _schema(
            {
                "x": {"type": "integer", "description": "Start relative x from 0 to 1000."},
                "y": {"type": "integer", "description": "Start relative y from 0 to 1000."},
                "x2": {"type": "integer", "description": "End relative x from 0 to 1000."},
                "y2": {"type": "integer", "description": "End relative y from 0 to 1000."},
                "button": {
                    "type": "string",
                    "enum": ["left", "right", "middle"],
                    "description": "Mouse button, default left.",
                },
                "duration_ms": {"type": "integer", "description": "Drag duration, default 600."},
            },
            ["x", "y", "x2", "y2"],
        ),
    },
    {
        "name": "screen_size",
        "description": "Return the screen size in pixels as widthxheight.",
        "inputSchema": _schema({}, []),
    },
]


def _text_result(text: str) -> dict[str, object]:
    return {"content": [{"type": "text", "text": text}]}


def _error_result(text: str) -> dict[str, object]:
    return {"content": [{"type": "text", "text": text}], "isError": True}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _string_list(value: object) -> list[str] | None:
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    return None


def _guarded(
    executor: PlatformExecutor, action: PlannedAction, call: str, args: tuple[object, ...]
) -> dict[str, object]:
    """Run the safety gate, then dispatch one executor method by name."""
    decision = check_action(action)
    if not decision.allowed:
        return _error_result(decision.reason)
    result: str = getattr(executor, call)(*args)
    return _text_result(result)


def _to_pixel(
    executor: PlatformExecutor, geometry: tuple[int, int, int, int], x: int, y: int
) -> tuple[int, int]:
    """Convert relative 0-1000 coordinates using one captured geometry."""
    win_x, win_y, win_w, win_h = geometry
    pixel_x = min(win_x + win_w - 1, max(win_x, round(win_x + x / 1000 * win_w)))
    pixel_y = min(win_y + win_h - 1, max(win_y, round(win_y + y / 1000 * win_h)))
    return pixel_x, pixel_y


def _call_tool(executor: PlatformExecutor, name: object, arguments: object) -> dict[str, object]:
    if not isinstance(name, str):
        return _error_result("tool name must be a string")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return _error_result("tool arguments must be an object")

    try:
        if name == "windows":
            return _text_result("\n".join(executor.windows()))
        if name == "screenshot":
            monitor = arguments.get("monitor")
            if monitor is not None and not _is_int(monitor):
                return _error_result("screenshot monitor must be an integer")
            data = executor.screenshot_b64(monitor)
            if data is None:
                return _text_result("no screenshot available")
            return {"content": [{"type": "image", "data": data, "mimeType": "image/png"}]}
        if name == "screen_size":
            width, height = executor.screen_size()
            return _text_result(f"{width}x{height}")
        if name == "launch":
            argv = _string_list(arguments.get("argv"))
            if argv is None:
                return _error_result("launch requires argv as a list of strings")
            action = PlannedAction(action="launch", argv=tuple(argv))
            return _guarded(executor, action, "launch", (tuple(argv),))
        if name == "click":
            x, y = arguments.get("x"), arguments.get("y")
            if not _is_int(x) or not _is_int(y):
                return _error_result("click requires integer x and y")
            button = arguments.get("button", "left")
            if not isinstance(button, str) or button not in CLICK_BUTTONS:
                return _error_result("click button must be left, right, or middle")
            action = PlannedAction(action="click", x=x, y=y, button=button)  # type: ignore[arg-type]
            decision = check_action(action)
            if not decision.allowed:
                return _error_result(decision.reason)
            pixel_x, pixel_y = _to_pixel(executor, executor.window_geometry(), x, y)  # type: ignore[arg-type]
            return _text_result(executor.click(pixel_x, pixel_y, button))
        if name == "type":
            text = arguments.get("text")
            if not isinstance(text, str):
                return _error_result("type requires a string text argument")
            action = PlannedAction(action="type", text=text)
            return _guarded(executor, action, "type_text", (text,))
        if name == "focus":
            query = arguments.get("query")
            if not isinstance(query, str):
                return _error_result("focus requires a string query argument")
            action = PlannedAction(action="focus", query=query)
            return _guarded(executor, action, "focus", (query,))
        if name == "scroll":
            delta_x, delta_y = arguments.get("delta_x"), arguments.get("delta_y")
            if not _is_int(delta_x) or not _is_int(delta_y):
                return _error_result("scroll requires integer delta_x and delta_y")
            action = PlannedAction(
                action="scroll",
                x=delta_x,
                y=delta_y,  # type: ignore[arg-type]
            )
            return _guarded(executor, action, "scroll", (delta_x, delta_y))
        if name == "hotkey":
            keys = _string_list(arguments.get("keys"))
            if not keys:
                return _error_result("hotkey requires keys as a non-empty list of strings")
            action = PlannedAction(
                action="hotkey",
                text="+".join(keys),  # type: ignore[arg-type]
            )
            return _guarded(executor, action, "hotkey", (tuple(keys),))
        if name == "key":
            key = arguments.get("key")
            if not isinstance(key, str) or not key.strip():
                return _error_result("key requires a non-empty string key argument")
            normalized = normalize_key(key)
            action = PlannedAction(action="key", text=normalized)
            return _guarded(executor, action, "key", (normalized,))
        if name == "mouse_move":
            x, y = arguments.get("x"), arguments.get("y")
            if not _is_int(x) or not _is_int(y):
                return _error_result("mouse_move requires integer x and y")
            action = PlannedAction(action="mouse_move", x=x, y=y)  # type: ignore[arg-type]
            decision = check_action(action)
            if not decision.allowed:
                return _error_result(decision.reason)
            pixel_x, pixel_y = _to_pixel(executor, executor.window_geometry(), x, y)  # type: ignore[arg-type]
            return _text_result(executor.mouse_move(pixel_x, pixel_y))
        if name == "double_click":
            x, y = arguments.get("x"), arguments.get("y")
            if not _is_int(x) or not _is_int(y):
                return _error_result("double_click requires integer x and y")
            button = arguments.get("button", "left")
            if not isinstance(button, str) or button not in CLICK_BUTTONS:
                return _error_result("double_click button must be left, right, or middle")
            action = PlannedAction(action="double_click", x=x, y=y, button=button)  # type: ignore[arg-type]
            decision = check_action(action)
            if not decision.allowed:
                return _error_result(decision.reason)
            pixel_x, pixel_y = _to_pixel(executor, executor.window_geometry(), x, y)  # type: ignore[arg-type]
            return _text_result(executor.double_click(pixel_x, pixel_y, button))
        if name == "hold_key":
            key = arguments.get("key")
            if not isinstance(key, str) or not key.strip():
                return _error_result("hold_key requires a non-empty string key argument")
            duration_ms = arguments.get("duration_ms", 500)
            if not _is_int(duration_ms):
                return _error_result("hold_key duration_ms must be an integer")
            normalized = normalize_key(key)
            action = PlannedAction(
                action="hold_key",
                text=normalized,
                duration_ms=duration_ms,  # type: ignore[arg-type]
            )
            return _guarded(executor, action, "hold_key", (normalized, duration_ms))
        if name == "mouse_hold":
            x, y = arguments.get("x"), arguments.get("y")
            if not _is_int(x) or not _is_int(y):
                return _error_result("mouse_hold requires integer x and y")
            button = arguments.get("button", "left")
            if not isinstance(button, str) or button not in CLICK_BUTTONS:
                return _error_result("mouse_hold button must be left, right, or middle")
            duration_ms = arguments.get("duration_ms", 500)
            if not _is_int(duration_ms):
                return _error_result("mouse_hold duration_ms must be an integer")
            action = PlannedAction(
                action="mouse_hold",
                x=x,
                y=y,
                button=button,
                duration_ms=duration_ms,  # type: ignore[arg-type]
            )
            decision = check_action(action)
            if not decision.allowed:
                return _error_result(decision.reason)
            pixel_x, pixel_y = _to_pixel(executor, executor.window_geometry(), x, y)  # type: ignore[arg-type]
            return _text_result(executor.mouse_hold(pixel_x, pixel_y, button, duration_ms))  # type: ignore[arg-type]
        if name == "drag":
            x, y = arguments.get("x"), arguments.get("y")
            x2, y2 = arguments.get("x2"), arguments.get("y2")
            if not (_is_int(x) and _is_int(y) and _is_int(x2) and _is_int(y2)):
                return _error_result("drag requires integer x, y, x2 and y2")
            button = arguments.get("button", "left")
            if not isinstance(button, str) or button not in CLICK_BUTTONS:
                return _error_result("drag button must be left, right, or middle")
            duration_ms = arguments.get("duration_ms", 600)
            if not _is_int(duration_ms):
                return _error_result("drag duration_ms must be an integer")
            action = PlannedAction(
                action="drag",
                x=x,
                y=y,
                x2=x2,
                y2=y2,
                button=button,
                duration_ms=duration_ms,  # type: ignore[arg-type]
            )
            decision = check_action(action)
            if not decision.allowed:
                return _error_result(decision.reason)
            geometry = executor.window_geometry()
            start_x, start_y = _to_pixel(executor, geometry, x, y)  # type: ignore[arg-type]
            end_x, end_y = _to_pixel(executor, geometry, x2, y2)  # type: ignore[arg-type]
            return _text_result(executor.drag(start_x, start_y, end_x, end_y, button, duration_ms))  # type: ignore[arg-type]
        return _error_result(f"unknown tool: {name}")
    except Exception as exc:  # noqa: BLE001 - executor failures are tool errors
        return _error_result(str(exc))


def _write(output_text: TextIO, payload: dict[str, object]) -> None:
    output_text.write(json.dumps(payload) + "\n")
    output_text.flush()


def serve(executor: PlatformExecutor, input_text: TextIO, output_text: TextIO) -> int:
    """Serve one MCP session: one JSON-RPC object per line until EOF."""
    for line in input_text:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            _write(
                output_text,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "parse error"},
                },
            )
            continue

        if not isinstance(request, dict):
            _write(
                output_text,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "invalid request"},
                },
            )
            continue
        if "id" not in request:
            # Notifications (no id) never get a response.
            continue

        request_id: object = request["id"]
        method = request.get("method")
        params = request.get("params")
        if not isinstance(params, dict):
            params = {}

        if method == "initialize":
            result: dict[str, object] = {
                "protocolVersion": _PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": dict(_SERVER_INFO),
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": _TOOLS}
        elif method == "tools/call":
            result = _call_tool(executor, params.get("name"), params.get("arguments", {}))
        else:
            _write(
                output_text,
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32601, "message": f"method not found: {method}"},
                },
            )
            continue

        _write(output_text, {"jsonrpc": "2.0", "id": request_id, "result": result})
    return 0


def main() -> int:
    """Run the MCP server over stdio with the X11 platform executor."""
    executor = X11Platform()
    try:
        return serve(executor, sys.stdin, sys.stdout)
    finally:
        close = getattr(executor, "close", None)
        if callable(close):
            close()


if __name__ == "__main__":
    sys.exit(main())
