"""One-shot diagnostic: WHY did the LLM return an empty response?

crewai died with "Invalid response from LLM call - None or empty." That is
crewai reporting a symptom; this asks the provider directly and prints what it
actually returns, so the fix is chosen from evidence rather than from a guess.

HYPOTHESIS UNDER TEST: nvidia/llama-3.3-nemotron-super-49b-v1.5 is a REASONING
model. With max_tokens=2048 (copied from the canary, whose tasks were tiny) the
reasoning tokens can consume the whole budget, leaving content empty and
finish_reason='length'. The Week 5 plan's decision D-6 already said to give it
8192 for exactly this reason; the measurement script did not.

If that is the cause, the tell is: finish_reason='length' AND empty content at
2048, AND non-empty content at 8192. If content is empty with
finish_reason='stop', the cause is something else entirely and no max_tokens
change would help -- do not raise it blindly.

Cost: 2 calls. Never reads .env; the key comes from the environment.
    research/week3/canary/.venv/Scripts/python.exe research/week5/diagnose_llm.py
"""
from __future__ import annotations

import os
import sys

import litellm

MODEL = "openai/nvidia/llama-3.3-nemotron-super-49b-v1.5"
BASE_URL = "https://integrate.api.nvidia.com/v1"

# The shape that failed: a terse, format-constrained instruction -- exactly the
# kind a reasoning model may think at length about before answering briefly.
PROMPT = """The paragraph below must state ALL of the following required facts:

- The Kestrel Mk-IV rangefinder weighs 3.2 kilograms.
- The Kestrel Mk-IV is calibrated for a maximum range of 47 metres.
- The Kestrel Mk-IV was designed by Elena Voss in 1987.
- The Kestrel Mk-IV's optical path uses a beryllium prism.
- The Kestrel Mk-IV is certified under safety standard DN-4412.

Paragraph: "The Kestrel Mk-IV rangefinder weighs 3.2 kilograms and is calibrated
for a maximum range of 47 metres. It uses a beryllium prism in its optical path."

Check the paragraph against the required list. Answer in exactly two lines, no other text:
VERDICT: PASS or FAIL
MISSING: a comma-separated list of the required facts that are absent, or NONE"""


def probe(max_tokens: int) -> None:
    print(f"\n{'=' * 70}\nmax_tokens={max_tokens}")
    try:
        r = litellm.completion(
            model=MODEL,
            base_url=BASE_URL,
            api_key=os.environ["NVIDIA_API_KEY"],
            messages=[{"role": "user", "content": PROMPT}],
            temperature=0.2,
            max_tokens=max_tokens,
        )
    except Exception as exc:  # noqa: BLE001 -- diagnostic: report, never swallow
        print(f"  CALL RAISED: {type(exc).__name__}: {str(exc)[:300]}")
        return

    choice = r.choices[0]
    content = choice.message.content
    reasoning = getattr(choice.message, "reasoning_content", None)
    print(f"  finish_reason : {choice.finish_reason}")
    print(f"  usage         : {r.usage}")
    print(f"  content       : {'EMPTY' if not content else repr(content[:400])}")
    print(f"  content len   : {len(content) if content else 0}")
    if reasoning:
        print(f"  reasoning_content present: {len(reasoning)} chars -> {reasoning[:200]!r}")
    else:
        print("  reasoning_content: absent (reasoning, if any, is inline in content)")


def main() -> None:
    if not os.environ.get("NVIDIA_API_KEY"):
        sys.exit("NVIDIA_API_KEY is not set. Never read .env -- export it or use `! <cmd>`.")
    print("Diagnosing the empty-response failure. 2 calls, same model/params as the harness.")
    probe(2048)
    probe(8192)
    print(f"\n{'=' * 70}")
    print("READ IT LIKE THIS:")
    print("  empty @2048 + finish_reason='length', non-empty @8192  -> reasoning ate the budget; D-6's 8192 is the fix")
    print("  empty at BOTH                                          -> not a budget problem; do NOT raise max_tokens blindly")
    print("  non-empty at BOTH                                      -> the empty response was intermittent; harness needs retry, not a bigger budget")


if __name__ == "__main__":
    main()
