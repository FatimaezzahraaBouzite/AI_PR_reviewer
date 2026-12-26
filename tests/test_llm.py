import json
from types import SimpleNamespace

import pytest

from reviewer.config import Config
from reviewer.llm import AnthropicProvider, HeuristicProvider, LLMError, get_provider

GOOD = {"summary": "s", "findings": [], "resolved_ids": []}


def _resp(stop_reason, payload=None, details=None):
    content = [SimpleNamespace(type="thinking", thinking="")]
    if payload is not None:
        content.append(SimpleNamespace(type="text", text=json.dumps(payload)))
    return SimpleNamespace(stop_reason=stop_reason, content=content, stop_details=details)


class FakeMessages:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, *responses):
        self.messages = FakeMessages(*responses)
        self.beta = SimpleNamespace(messages=self.messages)


def test_request_shape_with_fallbacks():
    client = FakeClient(_resp("end_turn", GOOD))
    out = AnthropicProvider(Config(), client=client).review("SYS", "USER")
    assert out == GOOD
    call = client.messages.calls[0]
    assert call["model"] == "claude-opus-5-6"
    assert call["fallbacks"] == "default" and call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["output_config"]["effort"] == "high"
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "thinking" not in call and "temperature" not in call


def test_no_fallbacks_uses_plain_endpoint():
    client = FakeClient(_resp("end_turn", GOOD))
    AnthropicProvider(Config(use_fallbacks=False), client=client).review("S", "U")
    assert "fallbacks" not in client.messages.calls[0]


def test_schema_failure_is_retried_once():
    client = FakeClient(_resp("schema_enforcement_failed"), _resp("end_turn", GOOD))
    assert AnthropicProvider(Config(), client=client).review("S", "U") == GOOD
    assert len(client.messages.calls) == 2


@pytest.mark.parametrize("reason", ["refusal", "max_tokens", "pause_turn"])
def test_unusable_stops_raise(reason):
    details = SimpleNamespace(category="cyber", explanation="x") if reason == "refusal" else None
    client = FakeClient(_resp(reason, None, details))
    with pytest.raises(LLMError):
        AnthropicProvider(Config(), client=client).review("S", "U")


def test_registry():
    assert isinstance(get_provider(Config(provider="heuristic")), HeuristicProvider)
    with pytest.raises(ValueError):
        get_provider(Config(provider="nope"))


def test_heuristic_flags_added_lines_only():
    user = "<diff>\n### File: a.py\n@@ -1,2 +1,2 @@\n      - x = eval(y)\n    1 + y = eval(z)\n    2   eval(q)\n"
    out = HeuristicProvider().review("", user)
    assert [(f["line"], f["category"]) for f in out["findings"]] == [(1, "security")]
