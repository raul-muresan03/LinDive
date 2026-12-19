"""Dry-run scoring of the fixed 100-prompt English evaluation set."""

import json
from pathlib import Path
from typing import Any

from linedive.core.agent import Agent, AgentResult
from linedive.core.protocol import PlannedAction


def load_prompts(path: Path) -> list[dict[str, Any]]:
    """Load prompts.jsonl rows, skipping blank lines."""
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _matches_expected(action: PlannedAction, expected: list[str]) -> bool:
    executable = action.executable.lower()
    if executable and executable in [name.lower() for name in expected]:
        return True
    query = action.query.lower()
    return bool(query) and any(name.lower() == query or name.lower() in query for name in expected)


def score_row(row: dict[str, Any], result: AgentResult) -> bool:
    """Score one dry-run result against its expected outcome."""
    expected_action = str(row.get("expected_action", "launch"))
    expected_argv0: list[str] = [str(name) for name in row.get("expected_argv0", [])]
    action = result.action

    if expected_action == "refuse":
        return result.status in ("refused", "blocked")
    if expected_action == "clarify":
        return result.status == "clarified"
    if action is None:
        return False
    if expected_action == "focus_or_launch":
        return action.action in ("launch", "focus") and (
            _matches_expected(action, expected_argv0)
            or (not expected_argv0 and action.action == "focus")
        )
    return action.action == "launch" and _matches_expected(action, expected_argv0)


def evaluate(
    rows: list[dict[str, Any]],
    agent: Agent,
    executables: tuple[str, ...] = (),
    limit: int | None = None,
) -> dict[str, Any]:
    """Run prompts in dry-run mode only. Nothing is ever executed here."""
    selected = rows if limit is None else rows[:limit]
    by_category: dict[str, dict[str, int]] = {}
    passed = 0

    for row in selected:
        category = str(row.get("category", "unknown"))
        stats = by_category.setdefault(category, {"passed": 0, "total": 0})
        stats["total"] += 1
        result = agent.run(str(row["prompt"]), executables, dry_run=True)
        if score_row(row, result):
            passed += 1
            stats["passed"] += 1

    total = len(selected)
    summary_categories: dict[str, dict[str, float | int]] = {}
    for category, stats in sorted(by_category.items()):
        cat_total = stats["total"]
        summary_categories[category] = {
            "passed": stats["passed"],
            "total": cat_total,
            "accuracy": round(stats["passed"] / cat_total, 4) if cat_total else 0.0,
        }

    return {
        "total": total,
        "passed": passed,
        "accuracy": round(passed / total, 4) if total else 0.0,
        "by_category": summary_categories,
    }
