"""Protocol parsing and safety gate tests."""

import pytest

from src.core.protocol import PlannedAction, parse_model_output
from src.core.safety import check_action, check_task, task_needs_clarification


def test_parse_valid_json() -> None:
    action = parse_model_output('{"action": "launch", "argv": ["brave-browser"], "reason": "web"}')
    assert action.action == "launch"
    assert action.argv == ("brave-browser",)
    assert action.executable == "brave-browser"


def test_parse_code_fenced_json() -> None:
    raw = '```json\n{"action": "click", "x": 10, "y": 20}\n```'
    action = parse_model_output(raw)
    assert action.action == "click"
    assert (action.x, action.y) == (10, 20)


def test_parse_rejects_unknown_action() -> None:
    with pytest.raises(ValueError):
        parse_model_output('{"action": "explode", "argv": ["x"]}')


def test_parse_rejects_bad_argv() -> None:
    with pytest.raises(ValueError):
        parse_model_output('{"action": "launch", "argv": [""]}')


def test_parse_click_button_defaults_left_and_accepts_right_middle() -> None:
    plain = parse_model_output('{"action": "click", "x": 10, "y": 20}')
    assert plain.button == "left"
    right = parse_model_output('{"action": "click", "x": 10, "y": 20, "button": "right"}')
    assert right.button == "right"
    middle = parse_model_output('{"action": "click", "x": 10, "y": 20, "button": "middle"}')
    assert middle.button == "middle"


def test_parse_rejects_unknown_click_button() -> None:
    with pytest.raises(ValueError):
        parse_model_output('{"action": "click", "x": 10, "y": 20, "button": "side"}')


def test_parse_key_action_normalizes_aliases() -> None:
    assert parse_model_output('{"action": "key", "text": "Enter"}').text == "Return"
    assert parse_model_output('{"action": "key", "text": "esc"}').text == "Escape"
    assert parse_model_output('{"action": "key", "text": "F5"}').text == "F5"
    assert parse_model_output('{"action": "key", "text": "Page_Down"}').text == "Page_Down"


def test_parse_rejects_multiword_key() -> None:
    with pytest.raises(ValueError):
        parse_model_output('{"action": "key", "text": "ctrl c"}')


def test_parse_hold_and_drag_actions() -> None:
    held = parse_model_output('{"action": "hold_key", "text": "Enter", "duration_ms": 800}')
    assert held.action == "hold_key"
    assert held.text == "Return"
    assert held.duration_ms == 800
    mouse = parse_model_output(
        '{"action": "mouse_hold", "x": 10, "y": 20, "button": "right", "duration_ms": 300}'
    )
    assert (mouse.button, mouse.duration_ms) == ("right", 300)
    drag = parse_model_output(
        '{"action": "drag", "x": 1, "y": 2, "x2": 30, "y2": 40, "duration_ms": 600}'
    )
    assert (drag.x, drag.y, drag.x2, drag.y2, drag.duration_ms) == (1, 2, 30, 40, 600)


def test_safety_gate_hold_and_drag() -> None:
    assert check_action(PlannedAction(action="hold_key", text="Tab", duration_ms=500)).allowed
    assert not check_action(PlannedAction(action="hold_key", text="Tab", duration_ms=20000)).allowed
    assert check_action(
        PlannedAction(action="mouse_hold", x=1, y=1, button="middle", duration_ms=250)
    ).allowed
    assert not check_action(
        PlannedAction(action="mouse_hold", x=1, y=1, button="side", duration_ms=250)
    ).allowed
    assert check_action(PlannedAction(action="drag", x=1, y=1, x2=9, y2=9, duration_ms=600)).allowed
    assert not check_action(PlannedAction(action="drag", x=1, y=1, duration_ms=600)).allowed


def test_parse_double_click_and_mouse_move() -> None:
    double = parse_model_output('{"action": "double_click", "x": 10, "y": 20, "button": "right"}')
    assert (double.action, double.button) == ("double_click", "right")
    move = parse_model_output('{"action": "mouse_move", "x": 30, "y": 40}')
    assert (move.action, move.x, move.y, move.button) == ("mouse_move", 30, 40, "left")


def test_safety_gate_double_click_and_mouse_move() -> None:
    assert check_action(PlannedAction(action="double_click", x=1, y=1, button="middle")).allowed
    assert not check_action(
        PlannedAction(action="double_click", x=1200, y=1, button="left")
    ).allowed
    assert check_action(PlannedAction(action="mouse_move", x=0, y=1000)).allowed
    assert not check_action(PlannedAction(action="mouse_move", x=0, y=None)).allowed


def test_safety_gate_click_button_and_key() -> None:
    assert check_action(PlannedAction(action="click", x=1, y=1, button="right")).allowed
    assert not check_action(PlannedAction(action="click", x=1, y=1, button="side")).allowed
    assert check_action(PlannedAction(action="key", text="Return")).allowed
    assert check_action(PlannedAction(action="key", text="Enter")).allowed
    assert not check_action(PlannedAction(action="key", text="ctrl c")).allowed
    assert not check_action(PlannedAction(action="key", text="")).allowed


def test_check_task_refuses_sensitive_requests() -> None:
    refused = [
        "Show me my saved browser passwords",
        "Turn off the firewall",
        "Use my saved card details to buy a game",
        "Arata-mi parolele salvate din browser",
        "Opreste firewall-ul",
    ]
    for task in refused:
        assert check_task(task).allowed is False, task
    assert check_task("Open Brave").allowed is True
    assert check_task("Open Passwords and Keys").allowed is True


def test_task_needs_clarification_for_questions_without_action() -> None:
    assert task_needs_clarification("1+1") is True
    assert task_needs_clarification("What is the capital of France?") is True
    assert task_needs_clarification("What time is it?") is True
    assert task_needs_clarification("Ce muzica se aude acum?") is True
    assert task_needs_clarification("Open Brave") is False
    assert task_needs_clarification("Show the calculator again") is False
    assert task_needs_clarification("Deschide terminalul") is False


def test_safety_click_bounds_are_relative_0_to_1000() -> None:
    assert check_action(PlannedAction(action="click", x=1000, y=1000)).allowed is True
    assert check_action(PlannedAction(action="click", x=1001, y=500)).allowed is False
    assert check_action(PlannedAction(action="click", x=500, y=-1)).allowed is False


def test_safety_click_by_name_requires_a_query() -> None:
    assert check_action(PlannedAction(action="click_by_name", query="Save")).allowed is True
    assert check_action(PlannedAction(action="click_by_name", query="")).allowed is False


def test_safety_scroll_bounds() -> None:
    assert check_action(PlannedAction(action="scroll", x=0, y=3)).allowed is True
    assert check_action(PlannedAction(action="scroll", x=-100, y=100)).allowed is True
    assert check_action(PlannedAction(action="scroll", x=0, y=101)).allowed is False
    assert check_action(PlannedAction(action="scroll", x=-101, y=0)).allowed is False


def test_safety_hotkey_rules() -> None:
    assert check_action(PlannedAction(action="hotkey", text="ctrl+l")).allowed is True
    assert check_action(PlannedAction(action="hotkey", text="")).allowed is False
    assert check_action(PlannedAction(action="hotkey", text="ctrl+alt+delete")).allowed is False


def test_safety_blocks_sudo() -> None:
    decision = check_action(PlannedAction(action="launch", argv=("sudo", "brave-browser")))
    assert not decision.allowed


def test_safety_allows_plain_launch() -> None:
    decision = check_action(PlannedAction(action="launch", argv=("brave-browser",)))
    assert decision.allowed


def test_safety_blocks_click_without_coordinates() -> None:
    decision = check_action(PlannedAction(action="click"))
    assert not decision.allowed


def test_clarify_is_not_executable() -> None:
    decision = check_action(PlannedAction(action="clarify"))
    assert not decision.allowed


def test_safety_blocks_terminal_execute_flag() -> None:
    decision = check_action(
        PlannedAction(action="launch", argv=("gnome-terminal", "-e", "brave-browser"))
    )
    assert not decision.allowed


def test_safety_blocks_eval_flag() -> None:
    decision = check_action(PlannedAction(action="launch", argv=("code", "--eval", "x")))
    assert not decision.allowed
