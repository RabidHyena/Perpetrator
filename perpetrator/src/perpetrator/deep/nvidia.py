from __future__ import annotations

from perpetrator.deep.openai_compat import OpenAICompatJudgeClient

_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_MODEL = "nvidia/llama-3.3-nemotron-super-49b-v1.5"
DEFAULT_KEY_ENV = "NVIDIA_API_KEY"


class NvidiaJudgeClient(OpenAICompatJudgeClient):
    """Preset of OpenAICompatJudgeClient for NVIDIA NIM -- the provider and
    model this project's judge was actually differential-tested against
    (research/week5/deep-judge-gate.md, Corpus v1's checker,
    research/week5/langgraph_chain_inject_live.py). Kept as a named,
    first-class class rather than folded anonymously into the generic path,
    since it is the one provider this project can claim causal-reasoning
    quality for.
    """

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        api_key_env: str = DEFAULT_KEY_ENV,
        max_tokens: int = 8192,
        temperature: float = 0.0,
    ):
        # api_key_env is overridable so the preset honours --judge-key-env
        # like every other provider path does. It names an env var, never a
        # key value -- the endpoint stays NVIDIA's either way.
        super().__init__(
            base_url=_BASE_URL, model=model, api_key_env=api_key_env,
            max_tokens=max_tokens, temperature=temperature,
        )
