"""Wayland platform tests: wlroots tools mocked at the subprocess boundary."""

import base64
import json
import struct
import subprocess
from pathlib import Path

import pytest

from src.platform.wayland import WaylandPlatform


class _Result:
    def __init__(self, returncode: int = 0, stdout: object = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _png(width: int, height: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"tail"


def test_screenshot_success_caches_size(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []
    png = _png(800, 600)

    def fake_run(args: list[str], **kwargs: object) -> _Result:
        captured.append(args)
        return _Result(0, stdout=png)

    monkeypatch.setattr("src.platform.wayland.subprocess.run", fake_run)
    monkeypatch.setattr("src.platform.wayland._downscale_png", lambda data: data)
    platform = WaylandPlatform()
    assert platform.screen_size() == (1920, 1080)
    shot = platform.screenshot_b64()
    assert captured == [["grim", "-"]]
    assert shot is not None
    assert base64.b64decode(shot) == png
    assert platform.screen_size() == (800, 600)


def test_screenshot_returns_none_when_grim_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "src.platform.wayland.subprocess.run",
        lambda *args, **kwargs: _Result(1, stdout=b"", stderr="no compositor"),
    )
    platform = WaylandPlatform()
    assert platform.screenshot_b64() is None
    assert platform.screen_size() == (1920, 1080)


def test_click_issues_absolute_mousemove_then_click(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> _Result:
        captured.append(args)
        return _Result()

    monkeypatch.setattr("src.platform.wayland.subprocess.run", fake_run)
    assert WaylandPlatform().click(100, 200) == "clicked 100,200"
    assert captured == [
        ["ydotool", "mousemove", "--absolute", "100", "200"],
        ["ydotool", "click", "0xC0"],
    ]


def test_click_buttons_and_key_issue_ydotool_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> _Result:
        captured.append(args)
        return _Result()

    monkeypatch.setattr("src.platform.wayland.subprocess.run", fake_run)
    platform = WaylandPlatform()
    platform.click(100, 200, "right")
    platform.click(100, 200, "middle")
    platform.key("Return")
    assert captured == [
        ["ydotool", "mousemove", "--absolute", "100", "200"],
        ["ydotool", "click", "0xC1"],
        ["ydotool", "mousemove", "--absolute", "100", "200"],
        ["ydotool", "click", "0xC2"],
        ["ydotool", "key", "Return"],
    ]


def test_mouse_move_double_click_and_hold_key_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> _Result:
        captured.append(args)
        return _Result()

    monkeypatch.setattr("src.platform.wayland.subprocess.run", fake_run)
    platform = WaylandPlatform()
    platform.mouse_move(100, 200)
    platform.double_click(100, 200, "right")
    platform.hold_key("Tab", 0)
    assert captured == [
        ["ydotool", "mousemove", "--absolute", "100", "200"],
        ["ydotool", "mousemove", "--absolute", "100", "200"],
        ["ydotool", "click", "0xC1", "0xC1"],
        ["ydotool", "key", "keydown:Tab"],
        ["ydotool", "key", "keyup:Tab"],
    ]
    with pytest.raises(RuntimeError):
        platform.mouse_hold(100, 200, "left", 100)
    with pytest.raises(RuntimeError):
        platform.drag(0, 0, 10, 10, "left", 100)


def test_type_uses_wtype_dashdash(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> _Result:
        captured.append(args)
        return _Result()

    monkeypatch.setattr("src.platform.wayland.subprocess.run", fake_run)
    assert WaylandPlatform().type_text("hello") == "typed 5 chars"
    assert captured == [["wtype", "--", "hello"]]


def test_hotkey_joins_keys_with_plus(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> _Result:
        captured.append(args)
        return _Result()

    monkeypatch.setattr("src.platform.wayland.subprocess.run", fake_run)
    assert WaylandPlatform().hotkey(("ctrl", "s")) == "pressed ctrl+s"
    assert captured == [["ydotool", "key", "ctrl+s"]]


def test_scroll_picks_wheel_codes_y_then_x(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> _Result:
        captured.append(args)
        return _Result()

    monkeypatch.setattr("src.platform.wayland.subprocess.run", fake_run)
    assert WaylandPlatform().scroll(delta_x=-2, delta_y=3) == "scrolled -2,3"
    assert captured == [
        ["ydotool", "click", "65", "65", "65"],
        ["ydotool", "click", "66", "66"],
    ]


def test_windows_parses_swaymsg_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    tree = {
        "id": 1,
        "type": "root",
        "name": "root",
        "nodes": [
            {
                "id": 2,
                "type": "output",
                "name": "HDMI-A-1",
                "nodes": [
                    {
                        "id": 3,
                        "type": "workspace",
                        "name": "1",
                        "window": None,
                        "app_id": None,
                        "nodes": [
                            {
                                "id": 4,
                                "type": "con",
                                "name": "Firefox - Mozilla",
                                "app_id": "firefox",
                                "window": 111,
                                "nodes": [],
                            },
                            {
                                "id": 5,
                                "type": "con",
                                "name": "Terminal",
                                "app_id": "org.gnome.Terminal",
                                "window": 222,
                                "nodes": [],
                            },
                        ],
                        "floating_nodes": [
                            {
                                "id": 6,
                                "type": "floating_con",
                                "name": "Calculator",
                                "app_id": "gnome-calculator",
                                "window": 333,
                                "nodes": [],
                            }
                        ],
                    }
                ],
            }
        ],
    }
    captured: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> _Result:
        captured.append(args)
        return _Result(0, stdout=json.dumps(tree))

    monkeypatch.setattr("src.platform.wayland.subprocess.run", fake_run)
    assert WaylandPlatform().windows() == ("Firefox - Mozilla", "Terminal", "Calculator")
    assert captured == [["swaymsg", "-t", "get_tree"]]


def test_windows_falls_back_to_wlrctl(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(args: list[str], **kwargs: object) -> _Result:
        if args[0] == "swaymsg":
            return _Result(1, stderr="no swaymsg socket")
        return _Result(0, stdout="* 0x00400003 Firefox\n  12345 Terminal\n\n")

    monkeypatch.setattr("src.platform.wayland.subprocess.run", fake_run)
    assert WaylandPlatform().windows() == ("Firefox", "Terminal")


def test_focus_uses_swaymsg_title_criteria_with_escaped_quotes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> _Result:
        captured.append(args)
        return _Result()

    monkeypatch.setattr("src.platform.wayland.subprocess.run", fake_run)
    assert WaylandPlatform().focus('My "App"') == 'focused window: My "App"'
    assert captured == [["swaymsg", '[title="My \\"App\\""] focus']]


def test_launch_resolves_via_which_and_popen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    platform = WaylandPlatform(log_path=tmp_path / "launched.log")
    windows_sequence = iter([(), (), ("Firefox window",)])
    monkeypatch.setattr(platform, "windows", lambda: next(windows_sequence))

    sleeps: list[float] = []
    monkeypatch.setattr("src.platform.wayland.shutil.which", lambda name: "/usr/bin/firefox")
    monkeypatch.setattr("src.platform.wayland.time.sleep", lambda seconds: sleeps.append(seconds))

    popen_calls: list[tuple[list[str], dict[str, object]]] = []

    class FakeProcess:
        pid = 4242

    def fake_popen(args: list[str], **kwargs: object) -> FakeProcess:
        popen_calls.append((args, dict(kwargs)))
        return FakeProcess()

    monkeypatch.setattr("src.platform.wayland.subprocess.Popen", fake_popen)

    result = platform.launch(("firefox", "--profile", "x"))

    assert result == "launched firefox pid=4242 window: Firefox window"
    assert sleeps == [0.25]
    assert len(popen_calls) == 1
    popen_args, popen_kwargs = popen_calls[0]
    assert popen_args == ["/usr/bin/firefox", "--profile", "x"]
    assert popen_kwargs["stdin"] is subprocess.DEVNULL
    assert popen_kwargs["stdout"] is popen_kwargs["stderr"]
    assert popen_kwargs["cwd"] == str(Path.home())
    assert popen_kwargs["start_new_session"] is True
