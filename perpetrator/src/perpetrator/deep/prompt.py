from __future__ import annotations

from perpetrator.models import RootCauseHypothesis

_CANDIDATE_ID_FIELD = "lost_content"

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


def candidate_id(candidate: RootCauseHypothesis) -> str:
    """Stable identifier for a candidate: the handoff's source->target event
    pair, exactly what chain[0]/chain[1] hold for every D2 hypothesis
    (context_corruption.py builds chain = [from] + path_from_to)."""
    return f"{candidate.chain[0]}->{candidate.chain[1]}"


def lost_content_of(candidate: RootCauseHypothesis) -> str:
    """The material D2 cited as lost (Task 3.4's Evidence field)."""
    return " ".join(e.quote for e in candidate.evidence if e.field == _CANDIDATE_ID_FIELD)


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
