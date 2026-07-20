"""The blocker acceptance test: redaction must catch a secret shaped exactly
like the real Week 3 crewai incident (opentelemetry-instrumentation-crewai's
_extract_attributes() dumping str(obj.__dict__) for an LLM object whose
api_key field is a live NVIDIA key) when that dump is quoted verbatim as
Evidence -- e.g. by a hypothetical D2 candidate whose lost content happened
to include a serialized LLM object. Never uses a real key value (see
research/week3/findings.md for why the original blob was purged, not just
redacted)."""
from __future__ import annotations

from perpetrator.models import Evidence, RootCauseHypothesis
from perpetrator.redact.boundary import redact_hypotheses

# Shape-accurate reproduction of the real leak mechanism, synthetic value.
_LEAK_SHAPED_DUMP = (
    "{'model': 'nvidia/llama-3.3-nemotron-super-49b-v1.5', "
    "'api_key': 'nvapi-FAKEkeyForTestingOnly1234567890ABCxyz', "
    "'base_url': 'https://integrate.api.nvidia.com/v1'}"
)


def test_secret_shaped_leak_is_caught_end_to_end():
    hypothesis = RootCauseHypothesis(
        chain=["researcher", "checker"],
        failure_type="context_corruption",
        confidence=0.8,
        narrative=f"Lost content: {_LEAK_SHAPED_DUMP}",
        evidence=[Evidence(event_id="researcher", quote=_LEAK_SHAPED_DUMP, field="lost_content")],
        detector="D2",
    )

    [redacted] = redact_hypotheses([hypothesis])

    assert "nvapi-FAKEkeyForTestingOnly1234567890ABCxyz" not in redacted.narrative
    assert "nvapi-FAKEkeyForTestingOnly1234567890ABCxyz" not in redacted.evidence[0].quote
    assert "[REDACTED:nvidia_key]" in redacted.evidence[0].quote
