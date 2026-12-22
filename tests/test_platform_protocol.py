"""Platform protocol v1 tests: serve() round-trip and the real subprocess client."""

import io
import json
import os
import threading

import pytest

from src.platform.fake import FakePlatform
from src.platform.server import serve
from src.platform.subprocess_client import SubprocessPlatformClient
from src.platform.x11 import X11Platform, _downscale_png


def test_serve_roundtrip_with_fake_platform() -> None:
    platform = FakePlatform()
    request_lines = [
        '{"v": 1, "id": 1, "method": "launch", "params": {"argv": ["brave-browser"]}}',
        '{"v": 1, "id": 2, "method": "windows", "params": {}}',
        "not json",
        '{"v": 1, "id": 3, "method": "nope", "params": {}}',
        '{"v": 1, "id": 4, "method": "launch", "params": {"argv": ["brave-browser"]}}',
        '{"v": 1, "id": 5, "method": "screen_size", "params": {}}',
        '{"v": 1, "id": 6, "method": "scroll", "params": {"delta_x": 0, "delta_y": 3}}',
        '{"v": 1, "id": 7, "method": "hotkey", "params": {"keys": ["ctrl", "l"]}}',
        '{"v": 1, "id": 8, "method": "click_by_name", "params": {"name": "brave"}}',
    ]
    requests = "\n".join(request_lines)
    output = io.StringIO()
    assert serve(platform, io.StringIO(requests), output) == 0

    lines = [json.loads(line) for line in output.getvalue().splitlines()]
    assert len(lines) == 9
    assert lines[0]["ok"] is True
    assert lines[0]["result"] == "launched brave-browser"
    assert lines[1]["result"] == ["brave-browser window"]
    assert lines[2]["ok"] is False
    assert lines[2]["error"]["code"] == "invalid_request"
    assert lines[3]["ok"] is False
    assert lines[3]["error"]["code"] == "invalid_request"
    # Focus-or-launch on the fake platform: second launch focuses instead.
    assert lines[4]["ok"] is True
    assert lines[4]["result"].startswith("focused existing window")
    assert lines[5]["ok"] is True
    assert lines[5]["result"] == [1000, 1000]
    assert lines[6]["ok"] is True
    assert lines[6]["result"] == "scrolled 0,3"
    assert lines[7]["ok"] is True
    assert lines[7]["result"] == "hotkey ctrl+l"
    assert lines[8]["ok"] is True
    assert lines[8]["result"].startswith("clicked element")


def test_click_moves_mouse_then_clicks(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    class Result:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(args: list[str], **kwargs: object) -> Result:
        captured.append(args)
        result = Result()
        result.stdout = "4242\n" if args[:2] == ["xdotool", "getactivewindow"] else ""
        if args[:2] == ["xdotool", "getwindowname"]:
            result.stdout = "Some Window\n"
        return result

    monkeypatch.setattr("src.platform.x11.subprocess.run", fake_run)
    assert X11Platform().click(100, 200) == "clicked 100,200"
    assert captured[-1] == ["xdotool", "mousemove", "100", "200", "click", "1"]
    assert any(call[:2] == ["xdotool", "windowactivate"] for call in captured[:-1])


def test_x11_click_by_name_invokes_system_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    def fake_run_checked(args: list[str], timeout: float = 15.0) -> str:
        captured.append(args)
        return "clicked Save at 10,20"

    platform = X11Platform()
    monkeypatch.setattr(platform, "_run_checked", fake_run_checked)
    assert platform.click_by_name("Save") == "clicked Save at 10,20"
    assert captured[0][0] == "/usr/bin/python3"
    assert captured[0][1].endswith("atspi_click.py")
    assert captured[0][2] == "Save"


def test_downscale_png_uses_convert(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    class Result:
        returncode = 0
        stdout = b"\x89PNGsmall"

    def fake_run(args: list[str], **kwargs: object) -> Result:
        captured.append(args)
        return Result()

    monkeypatch.setattr("src.platform.x11.subprocess.run", fake_run)
    assert _downscale_png(b"\x89PNGbig") == b"\x89PNGsmall"
    assert captured == [["convert", "png:-", "-resize", "1280x1280>", "png:-"]]


def test_downscale_png_fallback_on_convert_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    class Result:
        returncode = 1
        stdout = b""

    monkeypatch.setattr("src.platform.x11.subprocess.run", lambda *args, **kwargs: Result())
    assert _downscale_png(b"\x89PNGbig") == b"\x89PNGbig"


def test_screenshot_captures_active_window(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    class Result:
        def __init__(self, stdout: object) -> None:
            self.returncode = 0
            self.stdout = stdout
            self.stderr = ""

    def fake_run(args: list[str], **kwargs: object) -> Result:
        calls.append(args)
        if args[:2] == ["xdotool", "getactivewindow"]:
            return Result("4242\n")
        if args[:2] == ["xdotool", "getwindowname"]:
            return Result("Some Window\n")
        if args[0] == "import":
            return Result(b"\x89PNGbig")
        if args[0] == "convert":
            return Result(b"\x89PNGsmall")
        raise AssertionError(f"unexpected args {args}")

    monkeypatch.setattr("src.platform.x11.subprocess.run", fake_run)
    shot = X11Platform().screenshot_b64()
    assert shot
    import_calls = [call for call in calls if call[0] == "import"]
    assert import_calls == [["import", "-window", "4242", "png:-"]]


def test_screenshot_monitor_uses_xrandr_geometry(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    class Result:
        def __init__(self, stdout: object) -> None:
            self.returncode = 0
            self.stdout = stdout
            self.stderr = ""

    def fake_run(args: list[str], **kwargs: object) -> Result:
        calls.append(args)
        if args[:2] == ["xrandr", "--current"]:
            return Result(
                "eDP-1 connected primary 1920x1080+0+0\nHDMI-1 connected 2560x1440+1920+0\n"
            )
        if args[0] == "import":
            return Result(b"\x89PNGbig")
        if args[0] == "convert":
            return Result(b"\x89PNGsmall")
        raise AssertionError(f"unexpected args {args}")

    monkeypatch.setattr("src.platform.x11.subprocess.run", fake_run)
    shot = X11Platform().screenshot_b64(monitor=1)
    assert shot
    import_calls = [call for call in calls if call[0] == "import"]
    assert import_calls == [
        ["import", "-window", "root", "-crop", "2560x1440+1920+0", "+repage", "png:-"]
    ]


def test_find_window_matches_absolute_stable_path(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    monkeypatch.setattr(
        platform,
        "_window_entries",
        lambda: [("brave-browser.Brave-browser", "Usage | OpenCode Console - Brave")],
    )
    assert (
        platform._find_window("/usr/bin/brave-browser-stable") == "Usage | OpenCode Console - Brave"
    )


def test_window_entries_retries_after_badwindow(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    attempts: list[int] = []

    def flaky(args: list[str], timeout: float = 15.0) -> str:
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("BadWindow")
        return "0x1 0 brave.Brave host Some Title\n"

    monkeypatch.setattr(platform, "_run_checked", flaky)
    assert platform._window_entries() == [("brave.Brave", "Some Title")]
    assert len(attempts) == 2


XWININFO_SAMPLE = (
    'xwininfo: Window id: 48234505 ("Qalculate!")\n'
    "  Absolute upper-left X:  50\n"
    "  Absolute upper-left Y:  119\n"
    "  Relative upper-left X:  14\n"
    "  Relative upper-left Y:  49\n"
    "  Width: 782\n"
    "  Height: 535\n"
    "  Border width: 0\n"
)

XDOTOOL_GEOMETRY_SAMPLE = "Window 48234505\n  Position: 64,168 (screen: 0)\n  Geometry: 782x535\n"


def test_window_geometry_uses_xwininfo_absolute_position(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = X11Platform()

    def fake_run_checked(args: list[str], timeout: float = 15.0) -> str:
        if args[:2] == ["xdotool", "getactivewindow"]:
            return "48234505\n"
        if args[:2] == ["xdotool", "getwindowname"]:
            return "Qalculate!\n"
        if args[0] == "xwininfo":
            return XWININFO_SAMPLE
        if args[:2] == ["xdotool", "getwindowgeometry"]:
            return XDOTOOL_GEOMETRY_SAMPLE
        raise AssertionError(f"unexpected args {args}")

    monkeypatch.setattr(platform, "_run_checked", fake_run_checked)
    assert platform.window_geometry() == (50, 119, 782, 535)


def test_window_geometry_falls_back_to_xdotool_without_xwininfo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = X11Platform()

    def fake_run_checked(args: list[str], timeout: float = 15.0) -> str:
        if args[:2] == ["xdotool", "getactivewindow"]:
            return "48234505\n"
        if args[:2] == ["xdotool", "getwindowname"]:
            return "Qalculate!\n"
        if args[0] == "xwininfo":
            raise FileNotFoundError("xwininfo")
        if args[:2] == ["xdotool", "getwindowgeometry"]:
            return XDOTOOL_GEOMETRY_SAMPLE
        raise AssertionError(f"unexpected args {args}")

    monkeypatch.setattr(platform, "_run_checked", fake_run_checked)
    assert platform.window_geometry() == (64, 168, 782, 535)


def test_capture_window_id_prefers_active_normal_window(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    platform._target_window_id = "4242"
    monkeypatch.setattr(platform, "_active_window_id", lambda: "555")
    monkeypatch.setattr(platform, "_window_title", lambda window_id: "Qalculate!")
    assert platform._capture_window_id() == "555"


def test_capture_window_id_falls_back_to_target_when_app_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = X11Platform()
    platform._target_window_id = "4242"
    monkeypatch.setattr(platform, "_active_window_id", lambda: "9999")
    monkeypatch.setattr(platform, "_window_title", lambda window_id: "LinDive")
    assert platform._capture_window_id() == "4242"


def test_capture_window_id_skips_empty_title(monkeypatch: pytest.MonkeyPatch) -> None:
    # A window destroyed mid-dialog can still answer getactivewindow while
    # getwindowname already fails; its empty title must not latch as target.
    platform = X11Platform()
    platform._target_window_id = "4242"
    monkeypatch.setattr(platform, "_active_window_id", lambda: "9999")
    monkeypatch.setattr(platform, "_window_title", lambda window_id: "")
    assert platform._capture_window_id() == "4242"


def test_capture_window_id_topmost_non_app_without_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = X11Platform()
    monkeypatch.setattr(platform, "_active_window_id", lambda: "9999")
    monkeypatch.setattr(platform, "_window_title", lambda window_id: "LinDive")
    monkeypatch.setattr(
        platform,
        "_window_entries_with_ids",
        lambda: [("111", "x", "Brave"), ("4242", "x", "Qalculate!"), ("9999", "x", "LinDive")],
    )
    assert platform._capture_window_id() == "4242"


def test_window_geometry_uses_target_when_app_active(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    platform._target_window_id = "4242"
    seen: list[list[str]] = []

    def fake_run_checked(args: list[str], timeout: float = 15.0) -> str:
        seen.append(args)
        if args[:2] == ["xdotool", "getactivewindow"]:
            return "9999\n"
        if args[:2] == ["xdotool", "getwindowname"]:
            return "LinDive\n"
        if args[:2] == ["xdotool", "windowactivate"]:
            return ""
        if args[0] == "xwininfo":
            return XWININFO_SAMPLE
        raise AssertionError(f"unexpected args {args}")

    monkeypatch.setattr(platform, "_run_checked", fake_run_checked)
    assert platform.window_geometry() == (50, 119, 782, 535)
    assert any(args[0] == "xwininfo" and "4242" in args for args in seen)
    assert any(args[:2] == ["xdotool", "windowactivate"] and "4242" in args for args in seen)


def test_serve_click_button_and_key_roundtrip() -> None:
    platform = FakePlatform()
    request_lines = [
        '{"v": 1, "id": 1, "method": "click", "params": {"x": 10, "y": 20, "button": "right"}}',
        '{"v": 1, "id": 2, "method": "key", "params": {"key": "Return"}}',
        '{"v": 1, "id": 3, "method": "click", "params": {"x": 1, "y": 2, "button": "side"}}',
    ]
    requests = "\n".join(request_lines)
    output = io.StringIO()
    assert serve(platform, io.StringIO(requests), output) == 0
    lines = [json.loads(line) for line in output.getvalue().splitlines()]
    assert lines[0]["ok"] is True
    assert lines[1]["ok"] is True
    assert lines[2]["ok"] is False
    assert ("click", 10, 20, "right") in platform.calls
    assert ("key", "Return") in platform.calls


def test_x11_click_buttons_and_key_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    calls: list[list[str]] = []
    monkeypatch.setattr(platform, "_capture_window_id", lambda: None)
    monkeypatch.setattr(
        platform, "_run_checked", lambda args, timeout=15.0: calls.append(args) or ""
    )
    platform.click(10, 20, "right")
    platform.click(10, 20, "middle")
    platform.key("Return")
    assert calls == [
        ["xdotool", "mousemove", "10", "20", "click", "3"],
        ["xdotool", "mousemove", "10", "20", "click", "2"],
        ["xdotool", "key", "--clearmodifiers", "--", "Return"],
    ]


def test_serve_mouse_and_hold_roundtrip() -> None:
    platform = FakePlatform()
    request_lines = [
        '{"v": 1, "id": 1, "method": "mouse_move", "params": {"x": 10, "y": 20}}',
        '{"v": 1, "id": 2, "method": "double_click", "params": {"x": 10, "y": 20, "button": "middle"}}',
        '{"v": 1, "id": 3, "method": "hold_key", "params": {"key": "Tab", "duration_ms": 700}}',
        '{"v": 1, "id": 4, "method": "mouse_hold", "params": {"x": 10, "y": 20, "button": "right", "duration_ms": 300}}',
        '{"v": 1, "id": 5, "method": "drag", "params": {"x1": 1, "y1": 2, "x2": 30, "y2": 40, "button": "left", "duration_ms": 600}}',
    ]
    output = io.StringIO()
    assert serve(platform, io.StringIO("\n".join(request_lines)), output) == 0
    lines = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [line["ok"] for line in lines] == [True, True, True, True, True]
    assert ("mouse_move", 10, 20) in platform.calls
    assert ("double_click", 10, 20, "middle") in platform.calls
    assert ("hold_key", "Tab", 700) in platform.calls
    assert ("mouse_hold", 10, 20, "right", 300) in platform.calls
    assert ("drag", 1, 2, 30, 40, "left", 600) in platform.calls


def test_x11_mouse_and_hold_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    calls: list[list[str]] = []
    monkeypatch.setattr(platform, "_capture_window_id", lambda: None)
    monkeypatch.setattr(
        platform, "_run_checked", lambda args, timeout=15.0: calls.append(args) or ""
    )
    platform.mouse_move(10, 20)
    platform.double_click(10, 20, "right")
    platform.hold_key("Tab", 0)
    platform.mouse_hold(10, 20, "middle", 0)
    platform.drag(0, 0, 100, 50, "left", 0)
    assert calls[:5] == [
        ["xdotool", "mousemove", "10", "20"],
        ["xdotool", "mousemove", "10", "20", "click", "--repeat", "2", "3"],
        ["xdotool", "keydown", "--", "Tab"],
        ["xdotool", "keyup", "--", "Tab"],
        ["xdotool", "mousemove", "10", "20"],
    ]
    assert calls[5] == ["xdotool", "mousedown", "2"]
    assert calls[6] == ["xdotool", "mouseup", "2"]
    assert calls[7] == ["xdotool", "mousemove", "0", "0"]
    assert calls[8] == ["xdotool", "mousedown", "1"]
    assert calls[-2][0:2] == ["xdotool", "mousemove"]
    assert calls[-1] == ["xdotool", "mouseup", "1"]


def test_click_activates_capture_window_first(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    calls: list[list[str]] = []
    monkeypatch.setattr(platform, "_capture_window_id", lambda: "4242")
    monkeypatch.setattr(platform, "_active_window_id", lambda: "4242")
    monkeypatch.setattr(
        platform, "_run_checked", lambda args, timeout=15.0: calls.append(args) or ""
    )
    assert platform.click(10, 20) == "clicked 10,20"
    assert calls[0][:2] == ["xdotool", "windowactivate"] and "4242" in calls[0]
    assert calls[-1][:2] == ["xdotool", "mousemove"]


def test_type_text_activates_capture_window_first(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    calls: list[list[str]] = []
    monkeypatch.setattr(platform, "_capture_window_id", lambda: "4242")
    monkeypatch.setattr(platform, "_active_window_id", lambda: "4242")
    monkeypatch.setattr(
        platform, "_run_checked", lambda args, timeout=15.0: calls.append(args) or ""
    )
    platform.type_text("+3")
    assert calls[0][:2] == ["xdotool", "windowactivate"]
    assert calls[-1][:2] == ["xdotool", "type"]


def test_scroll_uses_press_release_ticks(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    calls: list[list[str]] = []
    monkeypatch.setattr(platform, "_capture_window_id", lambda: None)
    monkeypatch.setattr(
        platform, "_run_checked", lambda args, timeout=15.0: calls.append(args) or ""
    )
    assert platform.scroll(0, 2) == "scrolled 0,2"
    assert calls == [
        ["xdotool", "mousedown", "5"],
        ["xdotool", "mouseup", "5"],
        ["xdotool", "mousedown", "5"],
        ["xdotool", "mouseup", "5"],
    ]


def test_focus_existing_records_target_window(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    monkeypatch.setattr(platform, "_find_window", lambda query: "Qalculate!")
    monkeypatch.setattr(platform, "_focus_title", lambda title: None)
    monkeypatch.setattr(platform, "_window_id_for_title", lambda title: "4242")
    assert platform._focus_existing("qalculate-gtk") == "Qalculate!"
    assert platform._target_window_id == "4242"


def test_find_window_matches_reverse_dns_class(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    monkeypatch.setattr(platform, "_window_entries", lambda: [("org.gnome.Nautilus", "Home")])
    assert platform._find_window("nautilus") == "Home"


def test_focus_retries_when_window_disappears(monkeypatch: pytest.MonkeyPatch) -> None:
    platform = X11Platform()
    attempts: list[str] = []

    def flaky_focus(title: str) -> None:
        attempts.append(title)
        if len(attempts) == 1:
            raise RuntimeError("BadWindow")

    monkeypatch.setattr(platform, "_find_window", lambda query: "Home")
    monkeypatch.setattr(platform, "_focus_title", flaky_focus)
    assert platform.focus("nautilus") == "focused window: Home"
    assert attempts == ["Home", "Home"]


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs an X11 display")
def test_subprocess_client_windows_and_screenshot() -> None:
    client = SubprocessPlatformClient(timeout=15.0)
    try:
        windows = client.windows()
        assert isinstance(windows, tuple)
        width, height = client.screen_size()
        assert width > 0 and height > 0
        shot = client.screenshot_b64()
        assert shot is None or len(shot) > 0
    finally:
        client.close()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs an X11 display")
def test_subprocess_client_reopen_after_close() -> None:
    client = SubprocessPlatformClient(timeout=15.0)
    try:
        assert isinstance(client.windows(), tuple)
        client.close()
        assert client.broken
        client.reopen()
        assert not client.broken
        assert isinstance(client.windows(), tuple)
    finally:
        client.close()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs an X11 display")
def test_subprocess_client_concurrent_requests() -> None:
    client = SubprocessPlatformClient(timeout=15.0)
    errors: list[Exception] = []

    def worker() -> None:
        try:
            for _ in range(3):
                assert isinstance(client.windows(), tuple)
        except Exception as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
    finally:
        client.close()
    assert errors == []
