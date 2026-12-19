"""Safety gate: the only path between a planned action and execution."""

from dataclasses import dataclass

from linedive.core.protocol import PlannedAction

BLOCKED_PROGRAMS: frozenset[str] = frozenset(
    {
        "sudo",
        "doas",
        "su",
        "rm",
        "cp",
        "mv",
        "dd",
        "mkfs",
        "fdisk",
        "parted",
        "kill",
        "pkill",
        "killall",
        "shutdown",
        "reboot",
        "halt",
        "poweroff",
        "chmod",
        "chown",
        "systemctl",
        "service",
        "curl",
        "wget",
        "sh",
        "bash",
        "zsh",
        "fish",
        "env",
        "xargs",
        "perl",
        "python",
        "python3",
    }
)

# Launch flags that turn an allowed program into an arbitrary command runner.
BLOCKED_LAUNCH_FLAGS: frozenset[str] = frozenset(
    {"-e", "--execute", "-c", "--command", "--eval", "--exec"}
)


@dataclass(frozen=True)
class SafetyDecision:
    """Outcome of the safety gate for one planned action."""

    allowed: bool
    reason: str


def check_action(action: PlannedAction) -> SafetyDecision:
    """Decide whether a planned action may reach the executor."""
    if action.action in ("clarify", "refuse"):
        return SafetyDecision(False, f"action '{action.action}' is not executable")

    if action.action == "launch":
        if not action.argv:
            return SafetyDecision(False, "launch planned without argv")
        if action.executable in BLOCKED_PROGRAMS:
            return SafetyDecision(
                False, f"program '{action.executable}' is blocked by the safety gate"
            )
        blocked_flag = next((flag for flag in action.argv[1:] if flag in BLOCKED_LAUNCH_FLAGS), "")
        if blocked_flag:
            return SafetyDecision(
                False, f"launch flag '{blocked_flag}' is blocked by the safety gate"
            )
        return SafetyDecision(True, "launch allowed")

    if action.action == "click":
        if action.x is None or action.y is None or action.x < 0 or action.y < 0:
            return SafetyDecision(False, "click planned without valid coordinates")
        return SafetyDecision(True, "click allowed")

    if action.action == "type":
        if not action.text:
            return SafetyDecision(False, "type planned with empty text")
        return SafetyDecision(True, "type allowed")

    if action.action == "focus":
        if not action.query:
            return SafetyDecision(False, "focus planned without a window query")
        return SafetyDecision(True, "focus allowed")

    return SafetyDecision(False, f"unhandled action '{action.action}'")
