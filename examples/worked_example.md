# Worked example (provider: heuristic)

## Push 1: full review of the new PR

| Planted bug | Where | Caught |
|---|---|---|
| Hard-coded signing key | app/auth.py:8 | yes: Hard-coded credential |
| SQL injection (f-string query) | app/auth.py:18 | yes: Possible SQL injection |
| Lockout check lets one extra attempt through (> vs >=) | app/auth.py:27 | no |
| Password hash compared with == (timing attack) | app/auth.py:29 | yes: Timing-unsafe secret comparison |
| Bare except swallows database errors | app/auth.py:40 | yes: Exception swallowed |
| Session token is not signed (TODO left in) | app/auth.py:45 | yes: Unresolved TODO |

Caught 5 of 6 planted bugs; 5 comments in total.

## Push 2: author fixes two issues and adds an admin endpoint

| Planted bug | Where | Caught |
|---|---|---|
| eval() on a request parameter | app/admin.py:5 | yes: Dynamic code execution |

- New comments: 1 (Dynamic code execution)
- Marked fixed: 2 (Possible SQL injection, Timing-unsafe secret comparison)
- Old comments posted again: 0 (earlier issues still open and not re-posted: 3)

## What incremental review saves on push 2

| | Re-review whole PR | Incremental (this tool) |
|---|--:|--:|
| Changed lines sent | 161 | 12 |
| Prompt size (characters) | 8,252 | 3,740 |
| Prompt size (~tokens, chars/4) | 2,063 | 935 |
| LLM calls | 1 | 1 |

On the second push the reviewer read 93% fewer changed lines and sent 55% less input. The fixed system prompt is most of the remaining input here; on bigger PRs the saving tracks the line saving.
