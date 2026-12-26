"""Build docs/index.html (the live demo) from docs/template.html and the example diffs.

    python docs/build_demo.py [--repo https://github.com/you/ai-pr-reviewer]

The same file works as a GitHub Pages site (offline rules engine) and as a
claude.ai artifact, where it can also ask Claude for a live review.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from reviewer.llm import HeuristicProvider  # noqa: E402
from reviewer.prompt import SYSTEM_PROMPT  # noqa: E402

EX = ROOT / "examples"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="", help="link shown in the footer")
    args = ap.parse_args()

    rules = []
    for pattern, sev, cat, title, msg in HeuristicProvider.RULES:
        flags = "i" if pattern.flags & 2 else ""  # re.IGNORECASE
        rules.append({"pattern": pattern.pattern, "flags": flags, "severity": sev, "category": cat,
                      "title": title, "message": msg})
    data = {
        "system": SYSTEM_PROMPT,
        "push1": (EX / "push1_full.diff").read_text(),
        "push2": (EX / "push2_incremental.diff").read_text(),
        "push2full": (EX / "push2_full_pr.diff").read_text(),
        "sha1": "3f9c2e1a7d", "sha2": "b81d04c9e2",
        "rules": rules,
        "figs": [["93%", "fewer diff lines read on the second push"],
                 ["0", "old comments repeated after the new push"],
                 ["2 of 2", "fixes noticed and marked resolved"]],
        "bars": [{"label": "Changed lines sent", "full": 161, "inc": 12, "max": 161},
                 {"label": "Prompt tokens (estimate)", "full": 2063, "inc": 935, "max": 2063}],
        "repo": args.repo,
    }
    blob = json.dumps(data).replace("<", "\\u003c")
    html = (ROOT / "docs" / "template.html").read_text().replace("__DATA__", blob)
    (ROOT / "docs" / "index.html").write_text(html)
    print(f"wrote docs/index.html ({len(html):,} bytes)")


if __name__ == "__main__":
    main()
