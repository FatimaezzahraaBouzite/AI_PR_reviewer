from reviewer.findings import Finding, dedupe, parse_findings
from reviewer.memory import MARKER, ReviewRun, ReviewState, find_state_comment


def _f(**kw):
    base = dict(path="a.py", line=10, severity="high", category="bug", title="Null deref", message="m")
    base.update(kw)
    return Finding(**base)


def test_parse_findings_drops_bad_items():
    raw = {
        "summary": "ok",
        "findings": [
            {"path": "./a.py", "line": 3, "severity": "HIGH", "category": "bug", "title": "t", "message": "m",
             "suggestion": ""},
            {"path": "a.py", "line": "x", "severity": "high", "category": "bug", "title": "t", "message": "m"},
            {"path": "a.py", "line": 4, "severity": "urgent", "category": "bug", "title": "t", "message": "m"},
        ],
        "resolved_ids": ["abc"],
    }
    found, resolved, summary = parse_findings(raw)
    assert len(found) == 1 and found[0].path == "a.py" and found[0].severity == "high"
    assert resolved == ["abc"] and summary == "ok"


def test_dedupe_against_open_findings():
    old = _f()
    assert dedupe([_f(line=12, title="Possible None dereference")], [old]) == []  # reworded, nearby
    assert dedupe([_f(line=40, title="Null deref")], [old]) == []  # same title, code moved
    assert len(dedupe([_f(line=80)], [old])) == 1  # far away: a different issue
    assert len(dedupe([_f(category="security")], [old])) == 1


def test_fixed_findings_do_not_block_new_ones():
    old = _f(status="fixed")
    assert len(dedupe([_f()], [old])) == 1


def test_state_roundtrip_through_comment():
    st = ReviewState(pr_number=3, last_reviewed_sha="abc123", findings=[_f(message="has --> and `md`")])
    st.add_run(ReviewRun(sha="abc123", base_sha="", mode="full", at="now", new_findings=1))
    body = "## summary\n\n" + st.encode()
    assert MARKER in body and "-->" not in body.split(MARKER)[1][:-4]  # payload can't close the comment
    back = ReviewState.decode(body)
    assert back.last_reviewed_sha == "abc123"
    assert back.findings[0].message == "has --> and `md`"
    assert back.findings[0].id == st.findings[0].id
    assert back.runs[0].mode == "full"


def test_only_bot_comments_are_trusted():
    real = ReviewState(last_reviewed_sha="real").encode()
    forged = ReviewState(last_reviewed_sha="forged").encode()
    comments = [
        {"id": 1, "user": {"login": "github-actions[bot]"}, "body": real},
        {"id": 2, "user": {"login": "mallory"}, "body": forged},
    ]
    comment, state = find_state_comment(comments, "github-actions[bot]")
    assert comment["id"] == 1 and state.last_reviewed_sha == "real"


def test_garbage_marker_is_ignored():
    assert ReviewState.decode(f"<!-- {MARKER} !!!notbase64 -->") is None
    _, st = find_state_comment([{"user": {"login": "b"}, "body": "hi"}], "b")
    assert st.last_reviewed_sha == ""


def test_prune_keeps_state_small():
    st = ReviewState(findings=[_f(line=i, status="fixed", id=f"id{i}") for i in range(300)])
    st.encode()
    assert len(st.fixed_findings) == ReviewState.MAX_FIXED_KEPT
