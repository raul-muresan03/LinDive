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
