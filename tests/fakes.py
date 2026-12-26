"""Test doubles: a scripted LLM and an in-memory GitHub."""

from __future__ import annotations

import copy
from typing import Any

from reviewer.github_client import GitHubError
from reviewer.llm import Provider


class ScriptedProvider(Provider):
    """Returns queued responses and records every prompt it was sent."""

    name = "scripted"

    def __init__(self, *responses: dict[str, Any]):
        self.responses = list(responses)
        self.prompts: list[str] = []

    def review(self, system: str, user: str) -> dict[str, Any]:
        self.prompts.append(user)
        if not self.responses:
            return {"summary": "", "findings": [], "resolved_ids": []}
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return copy.deepcopy(r)


class FakeGitHub:
    """Implements the subset of GitHubClient the runner uses."""

    def __init__(self, pr_number: int = 7, bot: str = "github-actions[bot]"):
        self.pr_number = pr_number
        self.bot = bot
        self.head = ""
        self.pr_diff = ""
        self.compare_status: dict[tuple[str, str], str] = {}
        self.compare_diffs: dict[tuple[str, str], str] = {}
        self.issue_comments: list[dict[str, Any]] = []
        self.reviews: list[dict[str, Any]] = []
        self.review_comments: dict[int, list[dict[str, Any]]] = {}
        self.replies: list[tuple[int, str]] = []
        self.calls: list[str] = []
        self._next_id = 1000

    def _id(self) -> int:
        self._next_id += 1
        return self._next_id

    # reads
    def get_pr(self, number):
        self.calls.append("get_pr")
        return {"number": number, "title": "Add login", "body": "Adds a login flow.", "head": {"sha": self.head}}

    def get_pr_diff(self, number):
        self.calls.append("get_pr_diff")
        return self.pr_diff

    def compare(self, base, head):
        self.calls.append(f"compare {base[:4]}..{head[:4]}")
        status = self.compare_status.get((base, head))
        if status is None:
            raise GitHubError(404, "No common ancestor")
        return {"status": status}

    def compare_diff(self, base, head):
        self.calls.append(f"compare_diff {base[:4]}..{head[:4]}")
        return self.compare_diffs[(base, head)]

    def list_issue_comments(self, number):
        return copy.deepcopy(self.issue_comments)

    def list_review_comments(self, number, review_id):
        return copy.deepcopy(self.review_comments.get(review_id, []))

    # writes
    def create_review(self, number, commit_id, body, comments, event="COMMENT"):
        rid = self._id()
        self.reviews.append({"id": rid, "commit_id": commit_id, "body": body, "comments": comments, "event": event})
        self.review_comments[rid] = [dict(c, id=self._id()) for c in comments]
        return {"id": rid}

    def reply_to_review_comment(self, number, comment_id, body):
        self.replies.append((comment_id, body))
        return {"id": self._id()}

    def create_issue_comment(self, number, body):
        c = {"id": self._id(), "body": body, "user": {"login": self.bot}}
        self.issue_comments.append(c)
        return c

    def update_issue_comment(self, comment_id, body):
        for c in self.issue_comments:
            if c["id"] == comment_id:
                c["body"] = body
                return c
        raise GitHubError(404, "comment not found")
