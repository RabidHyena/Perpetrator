from __future__ import annotations

from perpetrator.models import Evidence, JudgedCandidate, JudgeVerdict, RootCauseHypothesis
from perpetrator.redact.boundary import redact_hypotheses, redact_report_config, redact_verdict


def _hypothesis_with_secret() -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=["evt-1", "evt-2"],
        failure_type="context_corruption",
        confidence=0.8,
        narrative="Lost content included nvapi-FAKEkeyForTestingOnly1234567890ABCxyz",
        evidence=[
            Evidence(
                event_id="evt-1",
                quote="api_key: nvapi-FAKEkeyForTestingOnly1234567890ABCxyz",
                field="lost_content",
            )
        ],
        detector="D2",
    )


def test_redact_hypotheses_strips_secret_from_narrative_and_quote():
    [redacted] = redact_hypotheses([_hypothesis_with_secret()])
    assert "nvapi-FAKEkeyForTestingOnly1234567890ABCxyz" not in redacted.narrative
    assert "[REDACTED:nvidia_key]" in redacted.narrative
    assert "nvapi-FAKEkeyForTestingOnly1234567890ABCxyz" not in redacted.evidence[0].quote


def test_redact_hypotheses_preserves_identifiers_and_structure():
    original = _hypothesis_with_secret()
    [redacted] = redact_hypotheses([original])
    assert redacted.chain == original.chain
    assert redacted.failure_type == original.failure_type
    assert redacted.confidence == original.confidence
    assert redacted.detector == original.detector
    assert redacted.evidence[0].event_id == original.evidence[0].event_id
    assert redacted.evidence[0].field == original.evidence[0].field


def test_redact_hypotheses_does_not_mutate_input():
    original = _hypothesis_with_secret()
    original_narrative = original.narrative
    redact_hypotheses([original])
    assert original.narrative == original_narrative


def test_redact_verdict_strips_secret_from_reasoning_and_abstention_reason():
    verdict = JudgeVerdict(
        ranked=[
            JudgedCandidate(
                candidate_id="a->b",
                rank=1,
                semantic_relevance=1.0,
                reasoning="Matches nvapi-FAKEkeyForTestingOnly1234567890ABCxyz exactly.",
            )
        ],
        decisive=False,
        abstention_reason="Ambiguous vs sk-FAKEtestonlykeyabcdefghijklmnop",
        model="nvidia/llama-3.3-nemotron-super-49b-v1.5",
    )
    redacted = redact_verdict(verdict)
    assert "nvapi-" not in redacted.ranked[0].reasoning
    assert "sk-FAKEtestonlykeyabcdefghijklmnop" not in (redacted.abstention_reason or "")
    assert redacted.ranked[0].candidate_id == "a->b"
    assert redacted.model == verdict.model


def test_redact_verdict_handles_none_abstention_reason():
    verdict = JudgeVerdict(ranked=[], decisive=True, abstention_reason=None)
    redacted = redact_verdict(verdict)
    assert redacted.abstention_reason is None


def test_report_config_metadata_is_redacted_too():
    """The parsing metadata `perp analyze` attaches to --json output carries
    repr()'d exceptions from Ingest. A pydantic ValidationError's repr embeds
    the offending INPUT VALUE, so a trace field holding a credential can reach
    the report through this path -- which bypassed the boundary entirely
    until now, unlike every other free-text field."""
    config = {
        "parsing": {
            "skipped": 1,
            "warnings": ["span abc raised ValueError(\"token=nvapi-FAKEkeyForTestingOnly1234567890ABCxyz\")"],
        }
    }

    redacted = redact_report_config(config)

    assert "nvapi-FAKEkeyForTestingOnly1234567890ABCxyz" not in str(redacted)
    assert "[REDACTED:" in redacted["parsing"]["warnings"][0]
    assert redacted["parsing"]["skipped"] == 1, "non-string metadata must survive untouched"
    assert "nvapi-" in str(config), "input must not be mutated"
