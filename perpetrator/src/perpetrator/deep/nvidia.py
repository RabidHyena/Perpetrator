from __future__ import annotations

import os

_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_MODEL = "nvidia/llama-3.3-nemotron-super-49b-v1.5"


class NvidiaJudgeClient:
    """JudgeClient against NVIDIA NIM's OpenAI-compatible endpoint -- the same
    provider and model that produced Corpus v1 and this substrate's checker
    (research/week5/langgraph_chain_inject_live.py).

    The ONLY import site of `openai` in the codebase, imported lazily inside
    __init__ so importing perpetrator.deep -- let alone the default analysis
    path -- never pulls in an HTTP stack (spec 4.8).

    max_tokens defaults high: this is a reasoning model, and its thinking
    tokens and its verdict share one budget. A truncated response would look
    exactly like "the judge failed to choose" -- a measurement artifact
    masquerading as a finding.

    Nothing here reads .env. The key comes from the environment; it is never
    logged, echoed, or persisted.
    """

    def __init__(self, model: str = DEFAULT_MODEL, max_tokens: int = 8192, temperature: float = 0.0):
        from openai import OpenAI  # lazy: keeps the default path free of an HTTP stack

        api_key = os.environ.get("NVIDIA_API_KEY")
        if not api_key:
            raise RuntimeError("NVIDIA_API_KEY is not set in the environment; --deep cannot run")
        self._client = OpenAI(base_url=_BASE_URL, api_key=api_key)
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
