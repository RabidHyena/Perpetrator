from __future__ import annotations

import json
import sys
from difflib import SequenceMatcher
from pathlib import Path

# Force UTF-8 on Windows console so Unicode chars in captured LLM output (e.g. box-drawing
# characters in architecture diagrams) don't crash printing — same fix as NoOB's cli.py.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from trace_utils import content_attrs, load_spans

# opentelemetry-instrumentation-langchain==0.62.1 uses consolidated JSON-array attributes,
# not the older indexed gen_ai.prompt.N.*/gen_ai.completion.N.* convention the original plan
# assumed — see otel-attributes.md's "Parser / instrumentation-library version matrix".
# The content-bearing attributes live on the LLM-call span (depth 2, e.g.
# "RetryingChatOpenAI.chat"), not on the agent-level traced_node span that wraps it — use
# inspect_trace.py to find the right span ids (the LLM-call child of each agent's node span).
INPUT_KEY = "gen_ai.input.messages"
OUTPUT_KEY = "gen_ai.output.messages"

MIN_BLOCK_SIZE = 50  # chars — filters out coincidental short matches (common words, punctuation)


def _extract_text(raw_json: str) -> str:
    """Parse a gen_ai.{input,output}.messages JSON array and join all text-part contents.

    Raw-string/substring matching on the JSON envelope is invalid: JSON escaping (quotes,
    newlines, unicode) shifts character offsets and would corrupt the match-ratio metric.
    Always parse the JSON and extract decoded message text before comparing.
    """
    if not raw_json:
        return ""
    try:
        messages = json.loads(raw_json)
    except json.JSONDecodeError:
        return ""
    chunks = []
    for message in messages:
        for part in message.get("parts", []):
            if part.get("type") == "text":
                chunks.append(part.get("content", ""))
    return "".join(chunks)


def prompt_text(span: dict) -> str:
    return _extract_text(content_attrs(span).get(INPUT_KEY, ""))


def completion_text(span: dict) -> str:
    return _extract_text(content_attrs(span).get(OUTPUT_KEY, ""))


def match_ratio(source_text: str, target_text: str, min_block_size: int = MIN_BLOCK_SIZE) -> tuple[float, list[str]]:
    """Sum of matching blocks >= min_block_size, as a fraction of source_text's length.

    Summing blocks (not just the single longest match) matters because carried content is
    often broken into several separated runs by wrapper text the target's prompt template
    inserts around it — a single find_longest_match would systematically undercount.
    """
    if not source_text or not target_text:
        return 0.0, []
    matcher = SequenceMatcher(None, source_text, target_text, autojunk=False)
    blocks = [b for b in matcher.get_matching_blocks() if b.size >= min_block_size]
    total = sum(b.size for b in blocks)
    excerpts = [source_text[b.a : b.a + b.size] for b in blocks]
    return total / len(source_text), excerpts


def main(path: str, source_span_id: str, target_span_id: str) -> None:
    spans = {s["spanId"]: s for s in load_spans(Path(path))}
    source = spans[source_span_id]
    target = spans[target_span_id]
    # Strictly output(A) vs input(B) — not "everything against everything," which would
    # mostly measure shared system-prompt boilerplate rather than carried content.
    source_completion = completion_text(source)
    target_prompt = prompt_text(target)
    ratio, excerpts = match_ratio(source_completion, target_prompt)
    print(f"source={source.get('name')} completion ({len(source_completion)} chars)")
    print(f"target={target.get('name')} prompt ({len(target_prompt)} chars)")
    print(f"sum of matching blocks (>= {MIN_BLOCK_SIZE} chars): {ratio:.2%} of source completion length")
    for i, excerpt in enumerate(excerpts):
        print(f"  block {i} ({len(excerpt)} chars): {excerpt[:200]}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
