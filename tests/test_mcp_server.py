"""MCP stdio server tests with a stub executor recording every call."""

import io
import json
from typing import Any

from src.mcp_server import serve


class StubExecutor:
    """Duck-typed executor implementing the full platform surface."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.screenshot: str | None = "QUJD"

    def launch(self, argv: tuple[str, ...]) -> str:
        self.calls.append(("launch", (argv,)))
        return f"launched {argv[0]}"

    def click(self, x: int, y: int, button: str = "left") -> str:
        self.calls.append(("click", (x, y, button)))
        return f"clicked {x},{y}"

    def key(self, key: str) -> str:
        self.calls.append(("key", (key,)))
        return f"pressed {key}"

    def mouse_move(self, x: int, y: int) -> str:
        self.calls.append(("mouse_move", (x, y)))
        return f"moved {x},{y}"

    def double_click(self, x: int, y: int, button: str = "left") -> str:
        self.calls.append(("double_click", (x, y, button)))
        return f"clicked {x},{y}"

    def hold_key(self, key: str, duration_ms: int) -> str:
        self.calls.append(("hold_key", (key, duration_ms)))
        return f"pressed {key}"

    def mouse_hold(self, x: int, y: int, button: str, duration_ms: int) -> str:
        self.calls.append(("mouse_hold", (x, y, button, duration_ms)))
        return f"clicked {x},{y}"

    def drag(self, x1: int, y1: int, x2: int, y2: int, button: str, duration_ms: int) -> str:
        self.calls.append(("drag", (x1, y1, x2, y2, button, duration_ms)))
        return f"dragged {x1},{y1}->{x2},{y2}"

    def type_text(self, text: str) -> str:
        self.calls.append(("type_text", (text,)))
        return f"typed {len(text)} chars"

    def focus(self, query: str) -> str:
        self.calls.append(("focus", (query,)))
        return f"focused window: {query}"

    def windows(self) -> tuple[str, ...]:
        self.calls.append(("windows", ()))
        return ("Terminal", "Browser")

    def screenshot_b64(self, monitor: int | None = None) -> str | None:
        self.calls.append(("screenshot_b64", (monitor,)))
        return self.screenshot

    def screen_size(self) -> tuple[int, int]:
        self.calls.append(("screen_size", ()))
        return (1920, 1080)

    def window_geometry(self) -> tuple[int, int, int, int]:
        self.calls.append(("window_geometry", ()))
        return (0, 0, 1920, 1080)

    def scroll(self, delta_x: int, delta_y: int) -> str:
        self.calls.append(("scroll", (delta_x, delta_y)))
        return f"scrolled {delta_x},{delta_y}"

    def hotkey(self, keys: tuple[str, ...]) -> str:
        self.calls.append(("hotkey", (keys,)))
        return f"hotkey {'+'.join(keys)}"


def _serve(executor: StubExecutor, lines: list[dict[str, Any] | str]) -> list[dict[str, Any]]:
    raw_input = "\n".join(line if isinstance(line, str) else json.dumps(line) for line in lines)
    output = io.StringIO()
    assert serve(executor, io.StringIO(raw_input), output) == 0
    return [json.loads(line) for line in output.getvalue().splitlines() if line.strip()]


def _tool_call(request_id: int, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }


def _content_text(response: dict[str, Any]) -> str:
    return str(response["result"]["content"][0]["text"])


def test_initialize_tools_list_and_windows_roundtrip() -> None:
    executor = StubExecutor()
    responses = _serve(
        executor,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            _tool_call(3, "windows", {}),
        ],
    )

    init_result = responses[0]["result"]
    assert init_result["protocolVersion"] == "2024-11-05"
    assert init_result["capabilities"] == {"tools": {}}
    assert init_result["serverInfo"] == {"name": "lindive", "version": "0.1.0"}

    tools = responses[1]["result"]["tools"]
    assert [tool["name"] for tool in tools] == [
        "windows",
        "screenshot",
        "launch",
        "click",
        "type",
        "focus",
        "scroll",
        "hotkey",
        "key",
        "mouse_move",
        "double_click",
        "hold_key",
        "mouse_hold",
        "drag",
        "screen_size",
    ]
    for tool in tools:
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"
        assert tool["inputSchema"]["additionalProperties"] is False

    tools_by_name = {tool["name"]: tool for tool in tools}
    assert tools_by_name["launch"]["inputSchema"]["required"] == ["argv"]
    assert tools_by_name["click"]["inputSchema"]["required"] == ["x", "y"]
    assert "0 to 1000" in tools_by_name["click"]["description"]

    assert "Terminal" in _content_text(responses[2])
    assert "Browser" in _content_text(responses[2])
    assert executor.calls == [("windows", ())]


def test_launch_allowed_reaches_executor() -> None:
    executor = StubExecutor()
    responses = _serve(executor, [_tool_call(1, "launch", {"argv": ["brave-browser"]})])

    assert _content_text(responses[0]) == "launched brave-browser"
    assert executor.calls == [("launch", (("brave-browser",),))]


def test_sudo_launch_blocked_by_safety_executor_not_called() -> None:
    executor = StubExecutor()
    responses = _serve(executor, [_tool_call(1, "launch", {"argv": ["sudo", "id"]})])

    result = responses[0]["result"]
    assert result["isError"] is True
    assert "sudo" in _content_text(responses[0])
    assert executor.calls == []


def test_screenshot_returns_image_content() -> None:
    executor = StubExecutor()
    responses = _serve(executor, [_tool_call(1, "screenshot", {})])

    content = responses[0]["result"]["content"][0]
    assert content == {"type": "image", "data": "QUJD", "mimeType": "image/png"}
    assert executor.calls == [("screenshot_b64", (None,))]


def test_screenshot_none_returns_text() -> None:
    executor = StubExecutor()
    executor.screenshot = None
    responses = _serve(executor, [_tool_call(1, "screenshot", {})])

    assert _content_text(responses[0]) == "no screenshot available"


def test_invalid_json_line_handled_and_server_continues() -> None:
    executor = StubExecutor()
    responses = _serve(
        executor,
        ["not json", {"jsonrpc": "2.0", "id": 7, "method": "ping", "params": {}}],
    )

    assert responses[0]["id"] is None
    assert responses[0]["error"]["code"] == -32700
    assert responses[1]["id"] == 7
    assert responses[1]["result"] == {}


def test_notification_gets_no_response() -> None:
    executor = StubExecutor()
    responses = _serve(
        executor,
        [
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}},
            "",
        ],
    )

    assert len(responses) == 1
    assert responses[0]["id"] == 1


def test_unknown_method_and_unknown_tool_errors() -> None:
    executor = StubExecutor()
    responses = _serve(
        executor,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "nope", "params": {}},
            _tool_call(2, "explode", {}),
        ],
    )

    assert responses[0]["error"]["code"] == -32601
    assert responses[1]["result"]["isError"] is True
    assert "explode" in _content_text(responses[1])
    assert executor.calls == []


def test_invalid_argument_type_is_error_executor_not_called() -> None:
    executor = StubExecutor()
    responses = _serve(executor, [_tool_call(1, "click", {"x": "10", "y": 20})])

    result = responses[0]["result"]
    assert result["isError"] is True
    assert executor.calls == []


def test_click_button_and_key_tools_reach_executor() -> None:
    executor = StubExecutor()
    responses = _serve(
        executor,
        [
            _tool_call(1, "click", {"x": 10, "y": 20, "button": "right"}),
            _tool_call(2, "key", {"key": "Enter"}),
        ],
    )

    assert _content_text(responses[0]) == "clicked 19,22"
    assert _content_text(responses[1]) == "pressed Return"
    assert executor.calls == [
        ("window_geometry", ()),
        ("click", (19, 22, "right")),
        ("key", ("Return",)),
    ]


def test_mouse_and_hold_tools_reach_executor() -> None:
    executor = StubExecutor()
    responses = _serve(
        executor,
        [
            _tool_call(1, "mouse_move", {"x": 10, "y": 20}),
            _tool_call(2, "double_click", {"x": 10, "y": 20, "button": "right"}),
            _tool_call(3, "hold_key", {"key": "Enter", "duration_ms": 700}),
            _tool_call(4, "mouse_hold", {"x": 10, "y": 20, "button": "middle", "duration_ms": 300}),
            _tool_call(
                5,
                "drag",
                {"x": 100, "y": 100, "x2": 900, "y2": 800, "button": "left", "duration_ms": 600},
            ),
        ],
    )

    assert _content_text(responses[0]) == "moved 19,22"
    assert _content_text(responses[1]) == "clicked 19,22"
    assert _content_text(responses[2]) == "pressed Return"
    assert _content_text(responses[3]) == "clicked 19,22"
    assert _content_text(responses[4]) == "dragged 192,108->1728,864"
    assert executor.calls == [
        ("window_geometry", ()),
        ("mouse_move", (19, 22)),
        ("window_geometry", ()),
        ("double_click", (19, 22, "right")),
        ("hold_key", ("Return", 700)),
        ("window_geometry", ()),
        ("mouse_hold", (19, 22, "middle", 300)),
        ("window_geometry", ()),
        ("drag", (192, 108, 1728, 864, "left", 600)),
    ]


def test_click_type_focus_reach_executor() -> None:
    executor = StubExecutor()
    responses = _serve(
        executor,
        [
            _tool_call(1, "click", {"x": 10, "y": 20}),
            _tool_call(2, "type", {"text": "hello"}),
            _tool_call(3, "focus", {"query": "Terminal"}),
            _tool_call(4, "screen_size", {}),
        ],
    )

    assert _content_text(responses[0]) == "clicked 19,22"
    assert _content_text(responses[1]) == "typed 5 chars"
    assert _content_text(responses[2]) == "focused window: Terminal"
    assert _content_text(responses[3]) == "1920x1080"
    assert executor.calls == [
        ("window_geometry", ()),
        ("click", (19, 22, "left")),
        ("type_text", ("hello",)),
        ("focus", ("Terminal",)),
        ("screen_size", ()),
    ]
