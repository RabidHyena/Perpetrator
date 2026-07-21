from __future__ import annotations

import pytest

# The `anthropic` SDK is the optional deep-anthropic extra, not a base
# dependency -- same convention as test_text_fuzzy.py's datasketch skip.
pytest.importorskip("anthropic")

from perpetrator.deep.anthropic import AnthropicJudgeClient


def test_missing_env_key_raises_naming_the_configured_env_var(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        AnthropicJudgeClient(model="claude-test-model")


def test_complete_extracts_text_blocks(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-test-key")
    client = AnthropicJudgeClient(model="claude-test-model")

    class _FakeBlock:
        type = "text"
        text = "the answer"

    class _FakeResponse:
        content = [_FakeBlock()]

    captured = {}

    def _fake_create(**kwargs):
        captured.update(kwargs)
        return _FakeResponse()

    client._client.messages.create = _fake_create
    result = client.complete("a prompt")

    assert result == "the answer"
    assert captured["model"] == "claude-test-model"
    assert captured["messages"] == [{"role": "user", "content": "a prompt"}]
