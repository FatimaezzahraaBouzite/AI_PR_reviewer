import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
EXAMPLES = ROOT / "examples"


@pytest.fixture
def push1_diff() -> str:
    return (EXAMPLES / "push1_full.diff").read_text()


@pytest.fixture
def push2_incremental() -> str:
    return (EXAMPLES / "push2_incremental.diff").read_text()


@pytest.fixture
def push2_full() -> str:
    return (EXAMPLES / "push2_full_pr.diff").read_text()


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    # Never pick up the repo's .ai-reviewer.yml or env overrides in tests.
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("AI_REVIEWER_MODEL", raising=False)
    monkeypatch.delenv("AI_REVIEWER_PROVIDER", raising=False)
