"""The whole flow against a fake GitHub: first push, second push, re-run,
force-push. No network: the LLM is scripted and GitHub is in memory."""

from reviewer.config import Config
from reviewer.github_runner import run_github_review
from reviewer.memory import ReviewState
from tests.fakes import FakeGitHub, ScriptedProvider

C1 = "c1" + "a" * 38
C2 = "c2" + "b" * 38
C2_REWRITTEN = "c9" + "f" * 38


def F(path, line, severity, category, title, message="details", suggestion=""):
    return dict(path=path, line=line, severity=severity, category=category, title=title,
                message=message, suggestion=suggestion)


PUSH1_REVIEW = {
    "summary": "Adds password login with lockout.",
    "findings": [
        F("app/auth.py", 18, "high", "security", "SQL injection in find_user",
          suggestion='    cur = conn.execute("SELECT ... WHERE name = ?", (username,))'),
        F("app/auth.py", 29, "high", "security", "Timing-unsafe hash comparison"),
        F("app/auth.py", 27, "medium", "bug", "Lockout allows one extra attempt"),
        F("app/auth.py", 8, "high", "security", "Hard-coded signing key"),
        F("app/ghost.py", 3, "high", "bug", "Made-up file"),        # path not in diff -> dropped
        F("app/auth.py", 900, "low", "suggestion", "Made-up line"),  # line not in diff -> dropped
    ],
    "resolved_ids": [],
}


def _first_push(gh, cfg=None):
    gh.head = C1
    provider = ScriptedProvider(PUSH1_REVIEW)
    report = run_github_review(gh, 7, cfg or Config(), provider)
    return report, provider


def _setup(push1_diff):
    gh = FakeGitHub()
    gh.pr_diff = push1_diff
    return gh


def _state(gh) -> ReviewState:
    return ReviewState.decode(gh.issue_comments[-1]["body"])


def test_first_push_posts_inline_review_and_memory(push1_diff):
    gh = _setup(push1_diff)
    report, provider = _first_push(gh)

    assert report.mode == "full"
    assert len(provider.prompts) == 1
    assert "### File: app/validators.py" in provider.prompts[0]  # full diff reviewed

    (review,) = gh.reviews
    assert review["commit_id"] == C1
    lines = sorted((c["path"], c["line"]) for c in review["comments"])
    assert lines == [("app/auth.py", 8), ("app/auth.py", 18), ("app/auth.py", 27), ("app/auth.py", 29)]
    sqli = next(c for c in review["comments"] if c["line"] == 18)
    assert "```suggestion" in sqli["body"] and sqli["side"] == "RIGHT"

    assert len(gh.issue_comments) == 1
    st = _state(gh)
    assert st.last_reviewed_sha == C1
    assert len(st.open_findings) == 4
    assert all(f.comment_id for f in st.open_findings)  # mapped back to inline comments
    assert "| 4 | 0 | 4 |" in gh.issue_comments[0]["body"]


def test_second_push_reviews_only_new_commits(push1_diff, push2_incremental, push2_full):
    gh = _setup(push1_diff)
    _first_push(gh)
    st = _state(gh)
    ids = {f.title: f.id for f in st.findings}

    gh.head = C2
    gh.pr_diff = push2_full
    gh.compare_status[(C1, C2)] = "ahead"
    gh.compare_diffs[(C1, C2)] = push2_incremental
    provider = ScriptedProvider({
        "summary": "Fixes the query and the comparison; adds an admin report.",
        "findings": [
            # The model repeats an old issue in new words -> must not be posted again.
            F("app/auth.py", 9, "high", "security", "Signing secret committed to source"),
            # It comments on an unchanged context line -> already reviewed last time.
            F("app/auth.py", 30, "medium", "bug", "Off-by-one in lockout check"),
            F("app/admin.py", 5, "high", "security", "eval() on user input"),
        ],
        "resolved_ids": [ids["SQL injection in find_user"], ids["Timing-unsafe hash comparison"], "not-a-real-id"],
    })
    report = run_github_review(gh, 7, Config(), provider)

    assert report.mode == "incremental" and report.since == C1
    prompt = provider.prompts[0]
    assert "only the changes pushed since the last review" in prompt.lower()
    assert "app/validators.py" not in prompt and "app/rate_limit.py" not in prompt
    assert ids["SQL injection in find_user"] in prompt  # memory is in the prompt

    new_review = gh.reviews[-1]
    assert [(c["path"], c["line"]) for c in new_review["comments"]] == [("app/admin.py", 5)]

    st = _state(gh)
    assert st.last_reviewed_sha == C2
    assert {f.title for f in st.fixed_findings} == {"SQL injection in find_user", "Timing-unsafe hash comparison"}
    assert {f.title for f in st.open_findings} == {
        "Lockout allows one extra attempt", "Hard-coded signing key", "eval() on user input"}
    assert len(gh.replies) == 2 and all("Looks addressed" in body for _, body in gh.replies)

    assert len(gh.issue_comments) == 1  # same sticky comment, updated in place
    body = gh.issue_comments[0]["body"]
    assert "Reviewed only the changes pushed since `c1aaaaa`" in body
    assert "| 1 | 2 | 3 |" in body
    assert [r.mode for r in st.runs] == ["full", "incremental"]


def test_same_head_is_not_reviewed_twice(push1_diff):
    gh = _setup(push1_diff)
    _first_push(gh)
    provider = ScriptedProvider()
    report = run_github_review(gh, 7, Config(), provider)
    assert report.mode == "already-reviewed" and provider.prompts == []
    assert len(gh.reviews) == 1


def test_force_push_falls_back_to_full_diff_without_repeats(push1_diff, push2_full):
    gh = _setup(push1_diff)
    _first_push(gh)
    gh.head = C2_REWRITTEN
    gh.pr_diff = push2_full  # compare raises 404: old sha no longer exists
    provider = ScriptedProvider({
        "summary": "",
        "findings": [F("app/auth.py", 8, "high", "security", "Hard-coded signing key"),
                     F("app/admin.py", 5, "high", "security", "eval() on user input")],
        "resolved_ids": [],
    })
    report = run_github_review(gh, 7, Config(), provider)
    assert report.mode == "full-after-force-push"
    assert "app/validators.py" in provider.prompts[0]
    assert [c["path"] for c in gh.reviews[-1]["comments"]] == ["app/admin.py"]
    assert "History was rewritten" in gh.issue_comments[0]["body"]


def test_base_branch_merge_is_not_reviewed(push1_diff):
    gh = _setup(push1_diff)
    _first_push(gh)
    merged = ("diff --git a/other/team_code.py b/other/team_code.py\n--- a/other/team_code.py\n"
              "+++ b/other/team_code.py\n@@ -1,0 +1,1 @@\n+x = eval(input())\n")
    gh.head = C2
    gh.compare_status[(C1, C2)] = "ahead"
    gh.compare_diffs[(C1, C2)] = merged  # only brought in by merging main
    provider = ScriptedProvider()
    report = run_github_review(gh, 7, Config(), provider)
    assert provider.prompts == []  # nothing of the author's to review
    assert report.outcome.new == []
    assert _state(gh).last_reviewed_sha == C2


def test_dry_run_posts_nothing(push1_diff):
    gh = _setup(push1_diff)
    gh.head = C1
    report = run_github_review(gh, 7, Config(), ScriptedProvider(PUSH1_REVIEW), dry_run=True)
    assert gh.reviews == [] and gh.issue_comments == []
    assert len(report.review_payload) == 4 and "AI code review" in report.summary_markdown


def test_min_severity_and_inline_cap(push1_diff):
    gh = _setup(push1_diff)
    _first_push(gh, Config(min_severity="high", max_inline_comments=2))
    assert len(gh.reviews[0]["comments"]) == 2
    st = _state(gh)
    assert {f.severity for f in st.findings} == {"high"}
    assert sum(1 for f in st.findings if f.inline) == 2


def test_provider_error_is_reported_not_fatal(push1_diff):
    from reviewer.llm import LLMError

    gh = _setup(push1_diff)
    gh.head = C1
    report = run_github_review(gh, 7, Config(), ScriptedProvider(LLMError("model declined")))
    assert report.outcome.errors and "model declined" in report.outcome.errors[0]
    assert "Problems during this run" in gh.issue_comments[0]["body"]


def test_file_removed_from_pr_closes_its_findings(push1_diff, push2_full):
    gh = _setup(push1_diff)
    _first_push(gh)
    without_auth = push2_full.split("diff --git a/app/auth.py")[0]
    gh.head = C2
    gh.pr_diff = without_auth
    gh.compare_status[(C1, C2)] = "ahead"
    gh.compare_diffs[(C1, C2)] = ""
    run_github_review(gh, 7, Config(), ScriptedProvider())
    st = _state(gh)
    assert st.open_findings == []
