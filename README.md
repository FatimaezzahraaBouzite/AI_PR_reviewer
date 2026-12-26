# AI PR Reviewer

An AI code reviewer for GitHub pull requests that **reads only the diff**, posts inline comments on the exact lines, and **remembers its earlier reviews**. When the author pushes again, it reviews only the commits added since its last review, does not repeat itself, and tells you which of its earlier comments are now fixed.

Built with Python, GitHub Actions, the GitHub REST API and Claude (Anthropic API). No database or server: the memory lives inside the bot's own PR comment.

**Live demo:** [Try the interactive demo](https://claude.ai/artifact/PXoUWEtaXXLyp2cR6RbWTj) · [Static demo on GitHub Pages](#live-demo)
<!-- After enabling GitHub Pages, replace the second link with https://<your-user>.github.io/ai-pr-reviewer/ -->

---

## Contents

- [The problem](#the-problem)
- [What it does](#what-it-does)
- [Result: a worked example with numbers](#result-a-worked-example-with-numbers)
- [Architecture](#architecture)
- [How the memory works](#how-the-memory-works)
- [Handling large diffs](#handling-large-diffs)
- [Setup](#setup)
- [Run it locally](#run-it-locally)
- [Tests](#tests)
- [Live demo](#live-demo)
- [Cost and limits](#cost-and-limits)
- [Security notes](#security-notes)
- [What I learned](#what-i-learned)
- [Ideas to extend](#ideas-to-extend)

---

## The problem

Code review is a bottleneck. Reviewers skim large diffs, miss the one line that matters (an unparameterized query, a `==` on a password hash), and spend time on issues a machine could flag.

The obvious fix, "send the PR to an LLM", has three problems in practice:

1. **It re-reads everything on every push.** A PR typically gets several pushes. Re-reviewing the whole PR each time wastes tokens, slows the feedback loop, and costs more as the PR grows.
2. **It has no memory.** A stateless bot re-posts the same comments after every push. Authors learn to ignore it.
3. **It doesn't close the loop.** When the author fixes something, nobody tells them the fix was seen, so the old comment just sits there.

This project solves all three: review only the new diff, remember what was said, and acknowledge fixes.

## What it does

On every `opened`, `synchronize` (new push) or `reopened` event:

- **First push:** reviews the full PR diff and posts a GitHub review with inline comments (severity, category, explanation, and a one-click ```` ```suggestion ```` block when there's an exact fix), plus a sticky summary comment.
- **Later pushes:** reviews **only** `last_reviewed_commit...head`. Open issues from earlier reviews are sent along so the model doesn't repeat them and can say which ones the new commits fixed. Fixed issues get a "✅ Looks addressed in `abc1234`" reply on the original comment, and the summary comment is updated in place.
- **Force pushes / rebases:** if the last reviewed commit is no longer an ancestor of the head, it falls back to the full diff, and memory still prevents repeats.
- **Merging `main` into the PR:** files that only changed because of the merge are not blamed on the author.

Each finding has: `path`, `line`, `severity` (high / medium / low), `category` (bug / security / suggestion), `title`, `message`, optional `suggestion`.

Example inline comment:

> 🔴 **High · Security**: SQL injection in `find_user`
>
> `username` is interpolated into the SQL string, so `' OR '1'='1` logs in as any user. Use a parameterized query.
> ```suggestion
>     cur = conn.execute("SELECT id, password_hash, salt, attempts FROM users WHERE name = ?", (username,))
> ```

Example summary comment after the second push:

> ## 🤖 AI code review
> Reviewed only the changes pushed since `3f9c2e1`, up to `b81d04c`.
>
> | New this push | Fixed this push | Still open |
> |:-:|:-:|:-:|
> | 1 | 2 | 4 |
>
> **New**
> - 🔴 `app/admin.py:5` **eval() on user input** (security)
>
> **Fixed since last review** ✅
> - ~~`app/auth.py:18` SQL injection in find_user~~
> - ~~`app/auth.py:29` Timing-unsafe hash comparison~~

## Result: a worked example with numbers

`examples/make_demo_pr.sh` builds a real git repo with a "login" PR that has **6 planted bugs**, then a second push that fixes 2 of them and adds a 7th (an `eval()` on a request parameter). `examples/measure.py` runs the reviewer on both pushes and measures the result.

The numbers below come from the **offline rules engine** that ships with the repo (`--provider heuristic`), so anyone can reproduce them without an API key: `python examples/measure.py`. Run `python examples/measure.py --provider anthropic` to get the same report from Claude.

**Push 1: full review of the new PR**

| Planted bug | Where | Caught by the offline engine |
|---|---|---|
| Hard-coded signing key | `app/auth.py:8` | yes |
| SQL injection (f-string query) | `app/auth.py:18` | yes |
| Lockout check lets one extra attempt through (`>` vs `>=`) | `app/auth.py:27` | no: a logic bug, the kind regexes can't see and the LLM is for |
| Password hash compared with `==` (timing attack) | `app/auth.py:29` | yes |
| Bare `except` swallows database errors | `app/auth.py:40` | yes |
| Session token is not signed (TODO left in) | `app/auth.py:45` | yes |

**Push 2: the author fixes two issues and adds an admin endpoint**

- New comments: **1** (the new `eval()`), caught.
- Earlier issues marked fixed: **2 of 2** (SQL injection, timing-unsafe comparison).
- Old comments posted again: **0** (3 earlier issues still open, tracked in memory, not re-posted).

**The measurable result: what incremental review saves on push 2**

| | Re-review the whole PR | Incremental (this tool) |
|---|--:|--:|
| Changed lines sent to the model | 161 | **12** |
| Prompt size (characters) | 8,252 | 3,740 |
| Prompt size (~tokens, chars ÷ 4) | 2,063 | 935 |

**On the second push the reviewer read 93% fewer changed lines and sent 55% less input.** The fixed system prompt is most of what remains in this small example; on a bigger PR the input saving approaches the line saving. Full output: [`examples/worked_example.md`](examples/worked_example.md).

## Architecture

```mermaid
flowchart LR
    A[PR opened / new push] --> B[GitHub Action<br/>ai-review.yml]
    B --> C{Memory in the<br/>summary comment?}
    C -- no --> D[Full PR diff]
    C -- yes, head is ahead --> E[Diff since<br/>last reviewed commit]
    C -- yes, history rewritten --> D
    D --> F[Parse + filter + chunk]
    E --> F
    F --> G[Prompt: numbered hunks<br/>+ open issues]
    G --> H[Claude<br/>structured JSON output]
    H --> I[Validate, anchor to<br/>real diff lines, de-duplicate]
    I --> J[Inline review comments]
    I --> K[Replies on fixed issues]
    I --> L[Sticky summary comment<br/>+ hidden state]
    L -. next push .-> C
```

### Modules

| File | Responsibility |
|---|---|
| `reviewer/cli.py` | Entry point: `github` mode (in Actions) and `local` mode (a diff file on your machine). |
| `reviewer/github_runner.py` | Decides the review scope (full / incremental / force-push fallback), runs the pipeline, posts results. |
| `reviewer/core.py` | Provider-agnostic pipeline: filter, chunk, prompt, call the LLM, validate, anchor lines, de-duplicate, update memory. |
| `reviewer/diff_parser.py` | Parses unified diffs into files, hunks and lines with old/new line numbers; knows which lines GitHub accepts for comments. |
| `reviewer/chunker.py` | Include/exclude globs, size limits, packing files into chunks, splitting huge files by hunk. |
| `reviewer/prompt.py` | Fixed system prompt (cacheable) and the per-chunk user prompt. |
| `reviewer/llm.py` | `Provider` interface, `AnthropicProvider` (Claude), `HeuristicProvider` (offline rules), and the registry. |
| `reviewer/findings.py` | The JSON schema, parsing and validation of findings, de-duplication. |
| `reviewer/memory.py` | `ReviewState`, encoding it into a hidden HTML comment, and finding the trusted state comment. |
| `reviewer/formatting.py` | Markdown for inline comments and the summary. |
| `reviewer/github_client.py` | The handful of GitHub REST calls used. |

### Design decisions

- **Line-numbered diffs in the prompt.** Each line is shown with its line number in the new file (`  18 + cur = conn.execute(...)`). LLMs are bad at counting lines in a raw diff; giving them the number removes most mis-anchored comments.
- **Structured outputs.** The request uses a JSON schema (`output_config.format`), so the answer always parses into findings. A `schema_enforcement_failed` stop is retried once; a refusal or truncated answer becomes an error in the summary instead of crashing the run.
- **Never trust the model's line numbers blindly.** A finding is kept only if its line is an added line in the reviewed diff *and* in the PR's own diff (so a merge from `main` isn't blamed on the author). Off-by-a-few numbers snap to the nearest added line; comments on unchanged context lines are dropped on incremental runs because that code was already reviewed.
- **De-duplication beyond exact matches.** LLMs reword titles between runs. A new finding counts as a repeat when it's in the same file and category and within 3 lines of an open one, or has the same title within 40 lines (code above it moved).
- **Swappable provider.** Anything with `review(system, user) -> dict` is a provider. Claude is the default; the offline rules engine doubles as the example of a custom provider.
- **Fallback on refusals.** Requests opt into Anthropic's server-side fallback (`fallbacks="default"`), so a policy decline on one model is retried on a fallback model inside the same call. Turn it off with `use_fallbacks: false`.
- **Prompt caching.** The system prompt is identical across chunks and runs and is marked `cache_control: ephemeral`.

## How the memory works

The requirement was: remember earlier reviews across pushes **without adding infrastructure**. Options considered:

| Option | Why not |
|---|---|
| A database or a key-value store | Needs hosting, credentials and cleanup for a bot that runs a few seconds per push. |
| Actions cache / artifacts | Caches can be evicted, artifacts expire, and both are awkward to read from a later workflow run. |
| A file committed to the PR branch | Pollutes the author's branch and history, and triggers another workflow run. |
| **A hidden marker in the bot's own PR comment** | ✅ Chosen. Scoped to the PR, lives as long as the PR, visible to the bot through the same API it already uses, zero setup. |

The bot keeps **one sticky summary comment** per PR. At the bottom is an HTML comment GitHub never renders:

```html
<!-- ai-pr-reviewer:state:v1 eyJ2ZXJzaW9uIjoxLCJsYXN0X3Jldmlld2VkX3NoYSI6... -->
```

The payload is base64-encoded JSON (so a `-->` inside a finding can't break out of the comment):

```json
{
  "version": 1,
  "pr_number": 42,
  "last_reviewed_sha": "b81d04c9e2...",
  "findings": [
    {"id": "3be1c0a2f1", "path": "app/auth.py", "line": 18, "severity": "high",
     "category": "security", "title": "SQL injection in find_user", "status": "fixed",
     "first_seen_sha": "3f9c2e1a7d...", "fixed_in_sha": "b81d04c9e2...", "comment_id": 1873340021}
  ],
  "runs": [{"sha": "3f9c2e1a7d...", "mode": "full", "new_findings": 4, "resolved": 0}, "..."]
}
```

Each run:

1. Lists the PR's comments and takes the newest one **written by the bot account** that carries the marker. Comments by anyone else are ignored, so a PR author can't plant fake memory that marks real bugs as fixed.
2. If `last_reviewed_sha == head`, stops (re-runs are free).
3. Calls `GET /compare/{last_reviewed_sha}...{head}`:
   - `ahead` → review only that diff (**incremental**),
   - `identical` → nothing to review,
   - `diverged` / `behind` / 404 (history rewritten) → full PR diff (**full-after-force-push**).
4. Sends the still-open findings for the files in each chunk to the model as "already reported".
5. Marks findings fixed when the model lists their id in `resolved_ids` (only ids it was shown are accepted), or when their file left the PR. Replies "looks addressed" on the original inline comment, using the `comment_id` saved in memory.
6. Writes the new state back into the same comment. Old fixed findings and run history are pruned so the comment stays well under GitHub's 65,536-character limit.

The workflow uses `concurrency: cancel-in-progress`, so if two pushes arrive quickly, the older run is cancelled. Memory only advances when a run finishes, so the next run simply covers both pushes.

## Handling large diffs

| Control (`.ai-reviewer.yml`) | Default | Effect |
|---|---|---|
| `exclude` | lock files, minified files, vendored code, images, notebooks | Never reviewed |
| `max_lines_per_file` | 1500 | Bigger files are listed as "not reviewed" (usually generated code) |
| `max_files` | 50 | Keeps the files with the most additions |
| `max_chunk_chars` | 60,000 | Files are packed into chunks; a single huge file is split hunk by hunk |
| `max_chunks` | 8 | Hard cap on LLM calls per push |

Nothing is dropped silently: every skipped file appears with its reason under "Not reviewed" in the summary. If one chunk fails (rate limit, refusal), the others are still posted and the failure is listed under "Problems during this run".

## Setup

1. **Copy the files into your repository**: `reviewer/`, `requirements.txt`, `.ai-reviewer.yml` and `.github/workflows/ai-review.yml`.
2. **Add your Anthropic API key** as a repository secret: *Settings → Secrets and variables → Actions → New repository secret*, name `ANTHROPIC_API_KEY`. Get a key from the [Claude Console](https://platform.claude.com/).
3. **Check workflow permissions**: the workflow asks for `pull-requests: write` and `contents: read` itself. If your organization forces read-only tokens, allow "Read and write permissions" under *Settings → Actions → General*.
4. **Open a pull request.** The review appears within a minute or two. Push again to see the incremental review.

Optional: change the model, effort, filters or severity threshold in `.ai-reviewer.yml`. The default model is `claude-opus-5-6`; note that it requires 30-day data retention on your Anthropic organization (use `claude-opus-5-5` under zero data retention). For a cheaper setup, set `model: claude-sonnet-5-6` or lower `effort`.

To fail the check when a new high-severity issue is found, change the last line of the workflow to `python -m reviewer github --fail-on-high`.

## Run it locally

```bash
pip install -r requirements-dev.txt

# No API key needed: the offline rules engine
python -m reviewer local examples/push1_full.diff --provider heuristic

# Simulate two pushes with memory kept in a JSON file
python -m reviewer local examples/push1_full.diff --provider heuristic --state .review-state.json --sha push1
python -m reviewer local examples/push2_incremental.diff --provider heuristic --state .review-state.json --sha push2 \
    --pr-diff examples/push2_full_pr.diff

# With Claude
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
git diff main... | python -m reviewer local -

# Against a real PR without posting anything
GITHUB_TOKEN=... GITHUB_REPOSITORY=owner/repo python -m reviewer github --pr 42 --dry-run
```

## Tests

```bash
pytest -q
```

40 tests, no network: the LLM is scripted and GitHub is an in-memory fake. They cover diff parsing (renames, deletions, binary files, "no newline" markers), filtering and chunking, the state round-trip and forged-state protection, the Claude request shape and every stop reason, and end-to-end flows: first push, incremental second push, re-run on the same commit, force push, a merge from `main`, dry run, severity filters and provider errors. `.github/workflows/tests.yml` runs them on every push.

## Live demo

The interactive demo ([`docs/index.html`](docs/index.html)) shows the sample PR as a GitHub-style diff with inline comments. You can switch between push 1 and push 2, see the summary counts and the memory JSON, and paste your own diff.

It runs in two places:

- **As a Claude page** ([link](https://claude.ai/artifact/PXoUWEtaXXLyp2cR6RbWTj)): visitors signed in to Claude can pick **Claude (live)** and get a real review of the sample PR or their own diff, using their own Claude account. No API key is in the page.
- **On GitHub Pages**: the same file works as a static site with the offline rules engine (no login, no key). Enable it under *Settings → Pages → Deploy from a branch → `main` / `docs`*. Rebuild it after changing the examples with `python docs/build_demo.py --repo https://github.com/<you>/ai-pr-reviewer`.

## Cost and limits

Pricing for `claude-opus-5-6` is $4 per million input tokens and $20 per million output tokens (check current pricing on Anthropic's site). Rough costs:

| Push | Input | Approximate cost |
|---|---|---|
| Small incremental push (tens of lines) | 1-3k tokens | about $0.01-0.03 |
| Full review of a medium PR (a few hundred lines) | 5-15k tokens | about $0.05-0.15 |
| Worst case per push (8 chunks × 60k chars) | about 120k tokens | about $0.50-1.50 |

Output (findings plus the model's reasoning) adds a few thousand tokens per chunk. Incremental review is what keeps a long-lived PR cheap: later pushes cost a fraction of the first.

Limits to know about:

- The model sees the diff plus a few context lines, not the whole repository. It can miss issues that depend on code elsewhere; the prompt tells it not to guess about code it can't see.
- PRs from forks don't get repository secrets, so the review is skipped there (with a warning).
- Inline comments only go on lines that are part of the PR's diff. Findings elsewhere are listed in the summary.
- GitHub's `suggestion` blocks replace the single commented line.

## Security notes

- The workflow checks out the **base** commit, not the PR, so a PR can't modify the reviewer or its config to exfiltrate `ANTHROPIC_API_KEY`. The PR's diff comes from the API.
- Only state written by the bot account is trusted.
- The diff is untrusted input sent to the model. The model's output can only become comments on the PR; it can't run code or change anything else.
- The token has only `pull-requests: write` and `contents: read`.

## What I learned

- **Diffs are harder than they look.** Mapping a model's "line 18" to a line GitHub will accept took a real unified-diff parser that tracks old and new line numbers, renames, deletions, binary files and `\ No newline at end of file`.
- **LLM output needs a contract and a referee.** Structured outputs made parsing reliable, but I still validate every finding against the actual diff: invented file paths, lines outside the diff and comments on unchanged code are dropped or snapped.
- **State without infrastructure.** Storing memory in a hidden, base64-encoded marker in the bot's own comment gave me persistence with zero setup, and made me think about trust (only the bot's comments count) and size limits (pruning).
- **Incremental review needs git-level reasoning.** "Changes since last review" means handling fast-forward pushes, force pushes, rebases and merges from `main` differently, using the compare API's `ahead` / `diverged` status.
- **De-duplication is fuzzy matching.** The same issue comes back reworded and a few lines lower after an edit; matching on file, category, distance and normalized title solved it.
- **Cost is a design constraint.** Reviewing only the new diff cut the input on a second push by 93% of changed lines; caching the fixed system prompt and capping chunks keep the worst case bounded.
- **Testing LLM apps without calling the LLM.** A scripted provider and an in-memory GitHub made the whole flow testable offline and deterministic.
- **CI/CD security basics.** Which commit a `pull_request` workflow checks out decides whether a PR can steal your secrets.

## Ideas to extend

- Resolve review threads automatically when an issue is fixed (needs the GraphQL API).
- `/ai-review` comment command to force a full re-review, or `/ai-ignore` to dismiss a finding and remember it.
- Feed a little more context per hunk (the enclosing function) when the diff alone is ambiguous.
- Per-path rules in the config (for example stricter checks under `api/`).
- Track precision over time: record which comments authors accept or dismiss.
- Package it as a reusable composite action (`uses: you/ai-pr-reviewer@v1`).
- Add other providers behind the same `Provider` interface.

### Adding a provider

```python
# reviewer/llm.py
class MyProvider(Provider):
    name = "mine"

    def __init__(self, cfg: Config):
        self.cfg = cfg

    def review(self, system: str, user: str) -> dict:
        # Call your model and return a dict matching REVIEW_SCHEMA:
        # {"summary": str, "findings": [...], "resolved_ids": [...]}
        ...

PROVIDERS["mine"] = MyProvider
```

Then set `provider: mine` in `.ai-reviewer.yml`.

## Project layout

```
.github/workflows/ai-review.yml   # the reviewer workflow
.github/workflows/tests.yml       # runs pytest
.ai-reviewer.yml                  # configuration
reviewer/                         # the package
tests/                            # 40 offline tests
examples/                         # demo PR script, diffs, measure.py, worked_example.md
docs/                             # interactive demo (GitHub Pages / Claude page)
```

## License

MIT
