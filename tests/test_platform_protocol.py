"""Platform protocol v1 tests: serve() round-trip and the real subprocess client."""

import io
import json
import os

import pytest

from lindive.platform.fake import FakePlatform
from lindive.platform.server import serve
from lindive.platform.subprocess_client import SubprocessPlatformClient
from lindive.platform.x11 import X11Platform


def test_serve_roundtrip_with_fake_platform() -> None:
    platform = FakePlatform()
    request_lines = [
        '{"v": 1, "id": 1, "method": "launch", "params": {"argv": ["firefox"]}}',
        '{"v": 1, "id": 2, "method": "windows", "params": {}}',
        "not json",
        '{"v": 1, "id": 3, "method": "nope", "params": {}}',
        '{"v": 1, "id": 4, "method": "launch", "params": {"argv": ["firefox"]}}',
    ]
    requests = "\n".join(request_lines)
    output = io.StringIO()
    assert serve(platform, io.StringIO(requests), output) == 0

    lines = [json.loads(line) for line in output.getvalue().splitlines()]
    assert len(lines) == 5
    assert lines[0]["ok"] is True
    assert lines[0]["result"] == "launched firefox"
    assert lines[1]["result"] == ["firefox window"]
    assert lines[2]["ok"] is False
    assert lines[2]["error"]["code"] == "invalid_request"
    assert lines[3]["ok"] is False
    assert lines[3]["error"]["code"] == "invalid_request"
    # Focus-or-launch on the fake platform: second launch focuses instead.
    assert lines[4]["ok"] is True
    assert lines[4]["result"].startswith("focused existing window")


def test_click_moves_mouse_then_clicks(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[str]] = []

    class Result:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(args: list[str], **kwargs: object) -> Result:
        captured.append(args)
        return Result()

    monkeypatch.setattr("lindive.platform.x11.subprocess.run", fake_run)
    assert X11Platform().click(100, 200) == "clicked 100,200"
    assert captured == [["xdotool", "mousemove", "100", "200", "click", "1"]]


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs an X11 display")
def test_subprocess_client_windows_and_screenshot() -> None:
    client = SubprocessPlatformClient(timeout=15.0)
    try:
        windows = client.windows()
        assert isinstance(windows, tuple)
        shot = client.screenshot_b64()
        assert shot is None or len(shot) > 0
    finally:
        client.close()
