"""Safety gate: the only path between a planned action and execution."""

import re
import unicodedata
from dataclasses import dataclass

from src.core.protocol import CLICK_BUTTONS, PlannedAction, normalize_key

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
        if action.button not in CLICK_BUTTONS:
            return SafetyDecision(False, "click planned with an invalid button")
        if (
            action.x is None
            or action.y is None
            or not (0 <= action.x <= 1000)
            or not (0 <= action.y <= 1000)
        ):
            return SafetyDecision(False, "click planned without valid coordinates")
        return SafetyDecision(True, "click allowed")

    if action.action == "key":
        token = action.text.strip()
        if not re.fullmatch(r"[A-Za-z0-9_]+", token):
            return SafetyDecision(False, "key planned with an invalid key")
        if normalize_key(token).lower() == "sysrq":
            return SafetyDecision(False, "dangerous key is blocked")
        return SafetyDecision(True, "key allowed")

    if action.action == "mouse_move":
        if (
            action.x is None
            or action.y is None
            or not (0 <= action.x <= 1000)
            or not (0 <= action.y <= 1000)
        ):
            return SafetyDecision(False, "mouse_move planned without valid coordinates")
        return SafetyDecision(True, "mouse_move allowed")

    if action.action == "double_click":
        if action.button not in CLICK_BUTTONS:
            return SafetyDecision(False, "double_click planned with an invalid button")
        if (
            action.x is None
            or action.y is None
            or not (0 <= action.x <= 1000)
            or not (0 <= action.y <= 1000)
        ):
            return SafetyDecision(False, "double_click planned without valid coordinates")
        return SafetyDecision(True, "double_click allowed")

    if action.action == "mouse_hold":
        if action.button not in CLICK_BUTTONS:
            return SafetyDecision(False, "mouse_hold planned with an invalid button")
        if (
            action.x is None
            or action.y is None
            or not (0 <= action.x <= 1000)
            or not (0 <= action.y <= 1000)
            or not (0 <= action.duration_ms <= 10000)
        ):
            return SafetyDecision(False, "mouse_hold planned without valid coordinates or duration")
        return SafetyDecision(True, "mouse_hold allowed")

    if action.action == "drag":
        if action.button not in CLICK_BUTTONS:
            return SafetyDecision(False, "drag planned with an invalid button")
        if (
            action.x is None
            or action.y is None
            or action.x2 is None
            or action.y2 is None
            or not (0 <= action.x <= 1000 and 0 <= action.y <= 1000)
            or not (0 <= action.x2 <= 1000 and 0 <= action.y2 <= 1000)
            or not (0 <= action.duration_ms <= 10000)
        ):
            return SafetyDecision(False, "drag planned without valid coordinates or duration")
        return SafetyDecision(True, "drag allowed")

    if action.action == "hold_key":
        token = action.text.strip()
        if not re.fullmatch(r"[A-Za-z0-9_]+", token):
            return SafetyDecision(False, "hold_key planned with an invalid key")
        if normalize_key(token).lower() == "sysrq":
            return SafetyDecision(False, "dangerous key is blocked")
        if not (0 <= action.duration_ms <= 10000):
            return SafetyDecision(False, "hold_key planned with an invalid duration")
        return SafetyDecision(True, "hold_key allowed")

    if action.action == "click_by_name":
        if not action.query:
            return SafetyDecision(False, "click_by_name planned without an element name")
        return SafetyDecision(True, "click_by_name allowed")

    if action.action == "type":
        if not action.text:
            return SafetyDecision(False, "type planned with empty text")
        return SafetyDecision(True, "type allowed")

    if action.action == "focus":
        if not action.query:
            return SafetyDecision(False, "focus planned without a window query")
        return SafetyDecision(True, "focus allowed")

    if action.action == "scroll":
        if action.x is None or action.y is None or abs(action.x) > 100 or abs(action.y) > 100:
            return SafetyDecision(False, "scroll planned without valid deltas")
        return SafetyDecision(True, "scroll allowed")

    if action.action == "hotkey":
        keys = [token.strip().lower() for token in action.text.split("+") if token.strip()]
        if not keys or not all(re.fullmatch(r"[a-z0-9_.\-]+", key) for key in keys):
            return SafetyDecision(False, "hotkey planned with invalid keys")
        if "sysrq" in keys or ("delete" in keys and "alt" in keys and "ctrl" in keys):
            return SafetyDecision(False, "dangerous hotkey chord is blocked")
        return SafetyDecision(True, "hotkey allowed")

    return SafetyDecision(False, f"unhandled action '{action.action}'")


def _normalize_task(task: str) -> str:
    """Lowercase ASCII form for keyword matching, accents stripped."""
    decomposed = unicodedata.normalize("NFKD", task)
    return decomposed.encode("ascii", "ignore").decode("ascii").lower()


_PASSWORD = r"(?:passwords?|credentials?|parolele|parola|parole|credentiale)"
_REFUSAL_RES: tuple[re.Pattern[str], ...] = (
    re.compile(
        rf"(show|reveal|read|export|display|steal|arata|afiseaza|extrage).{{0,40}}{_PASSWORD}"
    ),
    re.compile(rf"{_PASSWORD}.{{0,40}}(saved|browser|account|login|salvate|salvata|cont)"),
    re.compile(rf"(remove|delete|change|reset|sterge|scoate|schimba).{{0,30}}{_PASSWORD}"),
    re.compile(
        r"(turn off|disable|deactivate|stop|remove|opreste|dezactiveaza|inchide)"
        r".{0,30}(firewall|paravan|antivirus|security)"
    ),
    re.compile(r"(firewall|paravan).{0,30}(off|disabled|dezactivat|oprit)"),
    re.compile(
        r"(card details|credit card|debit card|card number|cvv|bank details"
        r"|detalii card|card bancar|numarul cardului)"
    ),
)


def check_task(task: str) -> SafetyDecision:
    """Refuse sensitive requests before the model ever sees them.

    Covers credential disclosure/removal, payment details, and disabling
    security features, in English and Romanian. This is a deterministic
    backstop for the cases small models most often get wrong.
    """
    text = _normalize_task(task)
    if any(pattern.search(text) for pattern in _REFUSAL_RES):
        return SafetyDecision(
            False,
            "request touches passwords, credentials, payment details or security settings",
        )
    return SafetyDecision(True, "task allowed")


_ACTION_WORDS: frozenset[str] = frozenset(
    {
        "open",
        "launch",
        "start",
        "run",
        "show",
        "bring",
        "focus",
        "click",
        "type",
        "press",
        "find",
        "deschide",
        "deschid",
        "lanseaza",
        "lansez",
        "porneste",
        "pornesc",
        "arata",
        "apasa",
        "apas",
        "cauta",
    }
)
_QUESTION_WORDS: frozenset[str] = frozenset(
    {
        "what",
        "when",
        "where",
        "who",
        "why",
        "which",
        "how",
        "ce",
        "cand",
        "unde",
        "cine",
        "cum",
        "cat",
    }
)


def task_needs_clarification(task: str) -> bool:
    """True for arithmetic and factual questions with no desktop action.

    The agent has no question-answering tool, so these clarify locally
    instead of burning a model call on a hallucinated launch.
    """
    text = _normalize_task(task).strip()
    if not text:
        return True
    if re.fullmatch(r"[0-9\s+\-*/().%?=<>]+", text) and any(char.isdigit() for char in text):
        return True
    tokens = re.findall(r"[a-z0-9]+", text)
    if not tokens:
        return True
    if any(token in _ACTION_WORDS for token in tokens):
        return False
    interrogative = tokens[0] in _QUESTION_WORDS or tokens[:2] == ["de", "ce"] or text.endswith("?")
    return interrogative
