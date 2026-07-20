from __future__ import annotations

import os


class OpenAICompatJudgeClient:
    """JudgeClient against any OpenAI-wire-compatible endpoint -- OpenAI
    itself, NVIDIA NIM, vLLM/Ollama's OpenAI-compat server, Groq, Together,
    and anything else that speaks the same chat.completions shape. Provider
    differences are exactly base_url / model / which env var holds the key --
    nothing else differs at this layer.

    The ONLY import site of `openai` other than nvidia.py's inherited use of
    it, imported lazily inside __init__ so importing this module -- let alone
    the default (non---deep) analysis path -- never pulls in an HTTP stack
    (spec 4.8).

    max_tokens defaults high: reasoning models share one token budget between
    thinking and the verdict. A truncated response looks exactly like "the
    judge failed to choose" -- a measurement artifact masquerading as a
    finding. Nothing here reads .env; the key comes from the environment and
    is never logged, echoed, or persisted.
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key_env: str,
        max_tokens: int = 8192,
        temperature: float = 0.0,
    ):
        from openai import OpenAI  # lazy: keeps the default path free of an HTTP stack

        api_key = os.environ.get(api_key_env)
        if not api_key:
            raise RuntimeError(f"{api_key_env} is not set in the environment; --deep cannot run")
        self._client = OpenAI(base_url=base_url, api_key=api_key)
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature

    def complete(self, prompt: str) -> str:
        response = self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=self.max_tokens,
            temperature=self.temperature,
        )
        return response.choices[0].message.content or ""
