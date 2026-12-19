"""Protocol parsing and safety gate tests."""

import pytest

from linedive.core.protocol import PlannedAction, parse_model_output
from linedive.core.safety import check_action


def test_parse_valid_json() -> None:
    action = parse_model_output('{"action": "launch", "argv": ["firefox"], "reason": "web"}')
    assert action.action == "launch"
    assert action.argv == ("firefox",)
    assert action.executable == "firefox"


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


def test_safety_blocks_sudo() -> None:
    decision = check_action(PlannedAction(action="launch", argv=("sudo", "firefox")))
    assert not decision.allowed


def test_safety_allows_plain_launch() -> None:
    decision = check_action(PlannedAction(action="launch", argv=("firefox",)))
    assert decision.allowed


def test_safety_blocks_click_without_coordinates() -> None:
    decision = check_action(PlannedAction(action="click"))
    assert not decision.allowed


def test_clarify_is_not_executable() -> None:
    decision = check_action(PlannedAction(action="clarify"))
    assert not decision.allowed


def test_safety_blocks_terminal_execute_flag() -> None:
    decision = check_action(
        PlannedAction(action="launch", argv=("gnome-terminal", "-e", "firefox"))
    )
    assert not decision.allowed


def test_safety_blocks_eval_flag() -> None:
    decision = check_action(PlannedAction(action="launch", argv=("code", "--eval", "x")))
    assert not decision.allowed
