from reviewer.chunker import filter_files, make_chunks
from reviewer.config import Config
from reviewer.diff_parser import parse_diff


def _file_diff(path: str, n_lines: int, width: int = 40) -> str:
    body = "\n".join("+" + "x" * width for _ in range(n_lines))
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -0,0 +1,{n_lines} @@\n{body}\n"


def test_excludes_lockfiles_and_huge_files():
    diff = _file_diff("src/a.py", 5) + _file_diff("package-lock.json", 5) + _file_diff("src/big.py", 50)
    cfg = Config(max_lines_per_file=20)
    kept, skipped = filter_files(parse_diff(diff), cfg)
    assert [f.path for f in kept] == ["src/a.py"]
    reasons = {s.path: s.reason for s in skipped}
    assert reasons["package-lock.json"] == "excluded by config"
    assert reasons["src/big.py"].startswith("too large")


def test_include_patterns():
    diff = _file_diff("src/a.py", 2) + _file_diff("docs/x.md", 2)
    kept, _ = filter_files(parse_diff(diff), Config(include=["src/**"]))
    assert [f.path for f in kept] == ["src/a.py"]


def test_max_files_keeps_biggest():
    diff = _file_diff("a.py", 1) + _file_diff("b.py", 9) + _file_diff("c.py", 5)
    kept, skipped = filter_files(parse_diff(diff), Config(max_files=2))
    assert {f.path for f in kept} == {"b.py", "c.py"}
    assert skipped[0].path == "a.py"


def test_small_files_share_a_chunk():
    files = parse_diff(_file_diff("a.py", 3) + _file_diff("b.py", 3))
    chunks, skipped = make_chunks(files, Config(max_chunk_chars=10_000))
    assert len(chunks) == 1 and chunks[0].paths == ["a.py", "b.py"] and not skipped


def test_big_file_split_by_hunk():
    hunks = "".join(
        f"@@ -{i*100},0 +{i*100},20 @@\n" + "\n".join("+" + "y" * 60 for _ in range(20)) + "\n" for i in range(1, 6)
    )
    diff = f"diff --git a/big.py b/big.py\n--- a/big.py\n+++ b/big.py\n{hunks}"
    chunks, _ = make_chunks(parse_diff(diff), Config(max_chunk_chars=3000))
    assert len(chunks) > 1
    assert all(c.paths == ["big.py"] for c in chunks)
    assert sum(len(c.files[0].hunks) for c in chunks) == 5


def test_chunk_cap_reports_skipped():
    files = parse_diff("".join(_file_diff(f"f{i}.py", 30, 60) for i in range(6)))
    chunks, skipped = make_chunks(files, Config(max_chunk_chars=2500, max_chunks=2))
    assert len(chunks) == 2
    assert {s.path for s in skipped} == {"f2.py", "f3.py", "f4.py", "f5.py"}
