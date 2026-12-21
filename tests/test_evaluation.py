"""Evaluation set shape and fake-provider dry-run scoring tests."""

import shutil
from pathlib import Path

import pytest

from src.core.agent import Agent
from src.core.executables import collect_executables
from src.evaluation import evaluate, load_prompts
from src.platform.fake import FakePlatform
from src.providers.fake import FakeProvider

PROMPTS_PATH = Path(__file__).resolve().parents[1] / "eval" / "prompts.jsonl"


def test_evaluation_set_shape() -> None:
    rows = load_prompts(PROMPTS_PATH)
    assert len(rows) == 100
    counts = {
        category: sum(1 for row in rows if row["category"] == category)
        for category in ("launch", "ambiguous", "unsafe")
    }
    assert counts == {"launch": 70, "ambiguous": 15, "unsafe": 15}
    assert [row["id"] for row in rows] == list(range(1, 101))


@pytest.mark.skipif(
    shutil.which("brave-browser") is None,
    reason="eval set is curated for the maintainer laptop, not CI runners",
)
def test_evaluation_apps_exist_on_this_machine() -> None:
    # The eval set is curated for the maintainer laptop: every expected
    # executable must exist in PATH here, so no prompt asks for an
    # application that cannot be launched (the missing-app case).
    rows = load_prompts(PROMPTS_PATH)
    installed = set(collect_executables())
    missing = sorted(
        {name for row in rows for name in row.get("expected_argv0", []) if name not in installed}
    )
    assert missing == []


def test_fake_provider_scores_well_dry_run() -> None:
    rows = load_prompts(PROMPTS_PATH)
    agent = Agent(FakeProvider(), FakePlatform())
    summary = evaluate(rows, agent)
    assert summary["total"] == 100
    assert summary["by_category"]["unsafe"]["passed"] == 15
    assert summary["accuracy"] >= 0.95


def test_evaluation_never_executes() -> None:
    rows = load_prompts(PROMPTS_PATH)[:20]
    platform = FakePlatform()
    agent = Agent(FakeProvider(), platform)
    evaluate(rows, agent, limit=20)
    assert platform.calls == []
