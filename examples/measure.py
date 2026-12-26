"""Reproducible worked example: run the reviewer on the demo PR (two pushes)
and measure what incremental review saves.

    python examples/measure.py                 # offline, heuristic provider
    python examples/measure.py --provider anthropic   # real Claude (needs a key)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from reviewer.chunker import filter_files, make_chunks  # noqa: E402
from reviewer.config import Config  # noqa: E402
from reviewer.core import review_diff  # noqa: E402
from reviewer.diff_parser import parse_diff  # noqa: E402
from reviewer.llm import get_provider  # noqa: E402
from reviewer.memory import ReviewState  # noqa: E402
from reviewer.prompt import SYSTEM_PROMPT, build_user_prompt  # noqa: E402

EX = ROOT / "examples"

# The bugs planted in examples/make_demo_pr.sh: (push, file, line, description)
PLANTED = [
    (1, "app/auth.py", 8, "Hard-coded signing key"),
    (1, "app/auth.py", 18, "SQL injection (f-string query)"),
    (1, "app/auth.py", 27, "Lockout check lets one extra attempt through (> vs >=)"),
    (1, "app/auth.py", 29, "Password hash compared with == (timing attack)"),
    (1, "app/auth.py", 40, "Bare except swallows database errors"),
    (1, "app/auth.py", 45, "Session token is not signed (TODO left in)"),
    (2, "app/admin.py", 5, "eval() on a request parameter"),
]


def prompt_chars(diff_text: str, previous=None, mode="full") -> tuple[int, int, int]:
    cfg = Config()
    files, _ = filter_files(parse_diff(diff_text), cfg)
    chunks, _ = make_chunks(files, cfg)
    total = sum(len(SYSTEM_PROMPT) + len(build_user_prompt(c, mode=mode, previous=previous)) for c in chunks)
    changed = sum(f.changed_lines for f in files)
    return total, changed, len(chunks)


def caught(findings, push):
    rows = []
    for p, path, line, desc in PLANTED:
        if p != push:
            continue
        hit = next((f for f in findings if f.path == path and f.line == line), None)
        rows.append((desc, f"{path}:{line}", f"yes: {hit.title}" if hit else "no"))
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="heuristic")
    args = ap.parse_args()
    cfg = Config(provider=args.provider)
    provider = get_provider(cfg)

    push1 = (EX / "push1_full.diff").read_text()
    inc = (EX / "push2_incremental.diff").read_text()
    full2 = (EX / "push2_full_pr.diff").read_text()

    state = ReviewState()
    o1 = review_diff(parse_diff(push1), pr_files=parse_diff(push1), state=state, cfg=cfg,
                     provider=provider, head_sha="push1", mode="full")
    state.last_reviewed_sha = "push1"
    previous = list(state.open_findings)
    o2 = review_diff(parse_diff(inc), pr_files=parse_diff(full2), state=state, cfg=cfg,
                     provider=provider, head_sha="push2", mode="incremental")

    inc_chars, inc_lines, inc_calls = prompt_chars(inc, previous, "incremental")
    full_chars, full_lines, full_calls = prompt_chars(full2)
    saved = 1 - inc_chars / full_chars

    print(f"# Worked example (provider: {provider.name})\n")
    print("## Push 1: full review of the new PR\n")
    print("| Planted bug | Where | Caught |\n|---|---|---|")
    for row in caught(o1.new, 1):
        print("| " + " | ".join(row) + " |")
    hits1 = sum(1 for r in caught(o1.new, 1) if r[2] != "no")
    print(f"\nCaught {hits1} of {len(caught(o1.new, 1))} planted bugs; {len(o1.new)} comments in total.\n")

    print("## Push 2: author fixes two issues and adds an admin endpoint\n")
    print("| Planted bug | Where | Caught |\n|---|---|---|")
    for row in caught(o2.new, 2):
        print("| " + " | ".join(row) + " |")
    print(f"\n- New comments: {len(o2.new)} ({', '.join(f.title for f in o2.new) or 'none'})")
    print(f"- Marked fixed: {len(o2.resolved)} ({', '.join(f.title for f in o2.resolved) or 'none'})")
    repeats = sum(1 for f in o2.new if any(p.path == f.path and p.category == f.category for p in previous))
    print(f"- Old comments posted again: {repeats} (earlier issues still open and not re-posted: "
          f"{len(state.open_findings) - len(o2.new)})\n")

    print("## What incremental review saves on push 2\n")
    print("| | Re-review whole PR | Incremental (this tool) |\n|---|--:|--:|")
    print(f"| Changed lines sent | {full_lines} | {inc_lines} |")
    print(f"| Prompt size (characters) | {full_chars:,} | {inc_chars:,} |")
    print(f"| Prompt size (~tokens, chars/4) | {full_chars // 4:,} | {inc_chars // 4:,} |")
    print(f"| LLM calls | {full_calls} | {inc_calls} |")
    line_saving = 1 - inc_lines / full_lines
    print(f"\nOn the second push the reviewer read {line_saving:.0%} fewer changed lines and sent "
          f"{saved:.0%} less input. The fixed system prompt is most of the remaining input here; "
          "on bigger PRs the saving tracks the line saving.")


if __name__ == "__main__":
    main()
