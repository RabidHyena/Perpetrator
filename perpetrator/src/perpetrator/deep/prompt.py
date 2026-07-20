from __future__ import annotations

from perpetrator.detectors.candidates import candidate_id, lost_content_of
from perpetrator.models import RootCauseHypothesis

_INSTRUCTIONS = """You are analyzing a failure in a multi-agent LLM pipeline.

One agent's output was passed to another agent, but part of the content did not
survive the handoff. Several such lossy handoffs happened. Most of them are
harmless: agents legitimately pass different subsets of context to different
recipients. At most one of them explains the downstream failure.

Your job: decide which lost content, IF ANY, semantically explains the failure.
Compare the MEANING of what was lost against what the downstream step actually
failed on. Do not reason about how much was lost, or how far apart the steps
are -- only about whether the missing meaning is what the failure is about.

THE DOWNSTREAM FAILURE:
{failure}

THE CANDIDATES (content that was lost in each handoff):
{candidates}

Answer with a single JSON object and nothing else:
{{
  "ranked": [
    {{"candidate_id": "<id>", "rank": 1, "semantic_relevance": 0.0-1.0, "reasoning": "<one sentence>"}}
  ],
  "decisive": true|false,
  "abstention_reason": "<why you cannot isolate one, or null>"
}}

Rank every candidate. Set "decisive": true ONLY if exactly one candidate
genuinely explains the failure and the others plainly do not. If several are
equally plausible, or none clearly explains it, set "decisive": false and say
why in "abstention_reason". Declining to name a culprit is a legitimate,
useful answer -- an invented one is not."""


def build_judge_prompt(candidates: list[RootCauseHypothesis], failure_description: str) -> str:
    """Pure, deterministic, offline. No network, no client, no I/O -- so the
    substance of the judge (what it is actually asked) is testable without
    touching a provider."""
    blocks = []
    for candidate in candidates:
        blocks.append(
            f"--- candidate_id: {candidate_id(candidate)}\n"
            f"lost content:\n{lost_content_of(candidate) or '(nothing recorded)'}\n"
        )
    return _INSTRUCTIONS.format(failure=failure_description, candidates="\n".join(blocks))
