"""Stdio JSON-lines server for a platform executor. Protocol v1, see docs/protocol.md."""

import json
import os
import sys
from typing import Any, TextIO

from src.core.agent import Executor
from src.core.protocol import CLICK_BUTTONS, normalize_key
from src.platform.wayland import WaylandPlatform
from src.platform.x11 import X11Platform


class _InvalidRequest(Exception):
    pass


def _error_response(request_id: int | None, code: str, message: str) -> dict[str, Any]:
    return {"v": 1, "id": request_id, "ok": False, "error": {"code": code, "message": message}}


def _argv_param(params: dict[str, Any]) -> tuple[str, ...]:
    raw = params.get("argv")
    if (
        not isinstance(raw, list)
        or not raw
        or not all(isinstance(part, str) and part != "" for part in raw)
    ):
        raise _InvalidRequest("argv must be a non-empty list of strings")
    return tuple(str(part) for part in raw)


def _int_param(params: dict[str, Any], name: str) -> int:
    value = params.get(name)
    if type(value) is not int:
        raise _InvalidRequest(f"{name} must be an integer")
    return value


def _str_param(params: dict[str, Any], name: str) -> str:
    value = params.get(name)
    if not isinstance(value, str):
        raise _InvalidRequest(f"{name} must be a string")
    return value


def _keys_param(params: dict[str, Any]) -> tuple[str, ...]:
    raw = params.get("keys")
    if (
        not isinstance(raw, list)
        or not raw
        or not all(isinstance(part, str) and part for part in raw)
    ):
        raise _InvalidRequest("keys must be a non-empty list of strings")
    return tuple(raw)


def _dispatch(executor: Executor, method: str, params: dict[str, Any]) -> object:
    if method == "launch":
        return executor.launch(_argv_param(params))
    if method == "click":
        button = params.get("button", "left")
        if not isinstance(button, str) or button not in CLICK_BUTTONS:
            raise _InvalidRequest("button must be left, right, or middle")
        return executor.click(_int_param(params, "x"), _int_param(params, "y"), button)
    if method == "key":
        return executor.key(normalize_key(_str_param(params, "key")))
    if method == "mouse_move":
        return executor.mouse_move(_int_param(params, "x"), _int_param(params, "y"))
    if method == "double_click":
        button = params.get("button", "left")
        if not isinstance(button, str) or button not in CLICK_BUTTONS:
            raise _InvalidRequest("button must be left, right, or middle")
        return executor.double_click(_int_param(params, "x"), _int_param(params, "y"), button)
    if method == "hold_key":
        return executor.hold_key(
            normalize_key(_str_param(params, "key")), _int_param(params, "duration_ms")
        )
    if method == "mouse_hold":
        button = params.get("button", "left")
        if not isinstance(button, str) or button not in CLICK_BUTTONS:
            raise _InvalidRequest("button must be left, right, or middle")
        return executor.mouse_hold(
            _int_param(params, "x"),
            _int_param(params, "y"),
            button,
            _int_param(params, "duration_ms"),
        )
    if method == "drag":
        button = params.get("button", "left")
        if not isinstance(button, str) or button not in CLICK_BUTTONS:
            raise _InvalidRequest("button must be left, right, or middle")
        return executor.drag(
            _int_param(params, "x1"),
            _int_param(params, "y1"),
            _int_param(params, "x2"),
            _int_param(params, "y2"),
            button,
            _int_param(params, "duration_ms"),
        )
    if method == "click_by_name":
        return executor.click_by_name(_str_param(params, "name"))
    if method == "type":
        return executor.type_text(_str_param(params, "text"))
    if method == "focus":
        return executor.focus(_str_param(params, "query"))
    if method == "scroll":
        return executor.scroll(_int_param(params, "delta_x"), _int_param(params, "delta_y"))
    if method == "hotkey":
        return executor.hotkey(_keys_param(params))
    if method == "windows":
        return list(executor.windows())
    if method == "screenshot":
        if "monitor" in params:
            monitor = _int_param(params, "monitor")
            if monitor < 0:
                raise _InvalidRequest("monitor must be >= 0")
            return executor.screenshot_b64(monitor)
        return executor.screenshot_b64()
    if method == "screen_size":
        width, height = executor.screen_size()
        return [width, height]
    if method == "window_geometry":
        win_x, win_y, win_w, win_h = executor.window_geometry()
        return [win_x, win_y, win_w, win_h]
    raise _InvalidRequest(f"unknown method: {method}")


def _handle_line(executor: Executor, line: str) -> dict[str, Any]:
    try:
        data = json.loads(line)
    except json.JSONDecodeError as exc:
        return _error_response(None, "invalid_request", str(exc))
    if not isinstance(data, dict):
        return _error_response(None, "invalid_request", "request is not a JSON object")

    raw_id = data.get("id")
    request_id = raw_id if type(raw_id) is int else None
    try:
        if type(data.get("v")) is not int or data.get("v") != 1:
            raise _InvalidRequest("unsupported protocol version")
        if type(raw_id) is not int:
            raise _InvalidRequest("id must be an integer")
        method = data.get("method")
        if not isinstance(method, str):
            raise _InvalidRequest("method must be a string")
        params = data.get("params", {})
        if not isinstance(params, dict):
            raise _InvalidRequest("params must be an object")
        result = _dispatch(executor, method, params)
    except _InvalidRequest as exc:
        return _error_response(request_id, "invalid_request", str(exc))
    except Exception as exc:  # noqa: BLE001 - executor failures become protocol errors
        return _error_response(request_id, "executor_error", str(exc))
    return {"v": 1, "id": request_id, "ok": True, "result": result}


def serve(executor: Executor, input_text: TextIO, output_text: TextIO) -> int:
    """Serve request lines until EOF. Returns the process exit code."""
    for line in input_text:
        if not line.strip():
            continue
        response = _handle_line(executor, line)
        output_text.write(json.dumps(response) + "\n")
        output_text.flush()
    return 0


def main() -> int:
    """Run the platform server on stdin/stdout (Wayland via LINDIVE_PLATFORM)."""
    executor: Executor = (
        WaylandPlatform() if os.environ.get("LINDIVE_PLATFORM") == "wayland" else X11Platform()
    )
    return serve(executor, sys.stdin, sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
