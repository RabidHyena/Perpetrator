from __future__ import annotations

import os


class AnthropicJudgeClient:
    """JudgeClient against the Anthropic Messages API. NOT OpenAI-wire
    compatible -- different request/response shape -- so this is a small,
    separate implementation of the same complete(prompt) -> str interface,
    not a preset of OpenAICompatJudgeClient. No default model: this
    project has not differential-tested any Anthropic model as a judge
    (only nvidia's nemotron, research/week5/deep-judge-gate.md), so the
    caller must name one explicitly rather than this class implying a
    validated choice.

    The ONLY import site of `anthropic` in the codebase, imported lazily
    inside __init__, same discipline as openai_compat.py's `openai` import.
    """

    def __init__(
        self,
        model: str,
        api_key_env: str = "ANTHROPIC_API_KEY",
        max_tokens: int = 8192,
        temperature: float = 0.0,
    ):
        from anthropic import Anthropic  # lazy: keeps the default path free of an HTTP stack

        api_key = os.environ.get(api_key_env)
        if not api_key:
            raise RuntimeError(f"{api_key_env} is not set in the environment; --deep cannot run")
        self._client = Anthropic(api_key=api_key)
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature

    def complete(self, prompt: str) -> str:
        response = self._client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(block.text for block in response.content if block.type == "text")
