import json

import pytest

from reviewer.cli import main
from reviewer.config import Config
from tests.conftest import EXAMPLES


def test_config_loads_yaml_and_rejects_typos(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text("model: claude-sonnet-5-6\nmin_severity: medium\n")
    cfg = Config.load(p)
    assert cfg.model == "claude-sonnet-5-6" and cfg.min_severity == "medium"
    p.write_text("min_severerity: high\n")
    with pytest.raises(ValueError, match="Unknown config keys"):
        Config.load(p)
    p.write_text("effort: extreme\n")
    with pytest.raises(ValueError):
        Config.load(p)


def test_repo_config_file_is_valid():
    Config.load(EXAMPLES.parent / ".ai-reviewer.yml")


def test_local_mode_two_pushes_with_memory(tmp_path, capsys):
    state = tmp_path / "state.json"
    args = ["local", "--provider", "heuristic", "--state", str(state), "--json"]

    assert main(args[:1] + [str(EXAMPLES / "push1_full.diff")] + args[1:] + ["--sha", "c1"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["mode"] == "full"
    titles = {f["title"] for f in first["new"]}
    assert {"Possible SQL injection", "Timing-unsafe secret comparison", "Hard-coded credential",
            "Exception swallowed"} <= titles

    assert main(args[:1] + [str(EXAMPLES / "push2_incremental.diff")] + args[1:]
                + ["--sha", "c2", "--pr-diff", str(EXAMPLES / "push2_full_pr.diff")]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["mode"] == "incremental"
    assert [f["title"] for f in second["new"]] == ["Dynamic code execution"]
    assert {f["title"] for f in second["resolved"]} == {"Possible SQL injection", "Timing-unsafe secret comparison"}
    saved = json.loads(state.read_text())
    assert saved["last_reviewed_sha"] == "c2" and len(saved["runs"]) == 2


def test_local_markdown_output(capsys):
    main(["local", str(EXAMPLES / "push1_full.diff"), "--provider", "heuristic"])
    out = capsys.readouterr().out
    assert "## 🤖 AI code review" in out and "ai-pr-reviewer:state" not in out
