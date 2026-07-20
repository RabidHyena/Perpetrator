from __future__ import annotations

import pytest

from perpetrator.deep.nvidia import DEFAULT_MODEL as NVIDIA_DEFAULT_MODEL
from perpetrator.deep.nvidia import NvidiaJudgeClient
from perpetrator.deep.openai_compat import OpenAICompatJudgeClient


def test_missing_env_key_raises_naming_the_configured_env_var(monkeypatch):
    monkeypatch.delenv("SOME_TEST_KEY_ENV", raising=False)
    with pytest.raises(RuntimeError, match="SOME_TEST_KEY_ENV"):
        OpenAICompatJudgeClient(base_url="https://example.test/v1", model="m", api_key_env="SOME_TEST_KEY_ENV")


def test_complete_sends_openai_wire_shaped_request(monkeypatch):
    monkeypatch.setenv("SOME_TEST_KEY_ENV", "fake-test-key")
    client = OpenAICompatJudgeClient(base_url="https://example.test/v1", model="m", api_key_env="SOME_TEST_KEY_ENV")

    captured = {}

    class _FakeMessage:
        content = "the answer"

    class _FakeChoice:
        message = _FakeMessage()

    class _FakeResponse:
        choices = [_FakeChoice()]

    def _fake_create(**kwargs):
        captured.update(kwargs)
        return _FakeResponse()

    client._client.chat.completions.create = _fake_create
    result = client.complete("a prompt")

    assert result == "the answer"
    assert captured["model"] == "m"
    assert captured["messages"] == [{"role": "user", "content": "a prompt"}]


def test_nvidia_client_is_a_preset_of_the_generic_client(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "fake-nvidia-key")
    client = NvidiaJudgeClient()
    assert isinstance(client, OpenAICompatJudgeClient)
    assert client.model == NVIDIA_DEFAULT_MODEL


def test_nvidia_client_still_requires_its_own_named_env_var(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="NVIDIA_API_KEY"):
        NvidiaJudgeClient()
