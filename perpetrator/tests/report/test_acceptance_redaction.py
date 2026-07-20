"""Gate 2: redaction must survive through BOTH renderers -- Reporter
inherits redaction, it does not bypass it. Reuses the exact synthetic
leak-shaped fixture the redaction plan's own acceptance test established
(perpetrator/tests/redact/test_acceptance_secret_leak.py) -- same fake
value, never a real one."""
from __future__ import annotations

from perpetrator.detectors import MergeResult
from perpetrator.models import Evidence, RootCauseHypothesis
from perpetrator.report.json_report import render_json
from perpetrator.report.terminal import render_terminal

_LEAK_SHAPED_DUMP = (
    "{'model': 'nvidia/llama-3.3-nemotron-super-49b-v1.5', "
    "'api_key': 'nvapi-FAKEkeyForTestingOnly1234567890ABCxyz', "
    "'base_url': 'https://integrate.api.nvidia.com/v1'}"
)


def _hypothesis_with_secret() -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=["researcher", "checker"],
        failure_type="context_corruption",
        confidence=0.8,
        narrative=f"Lost content: {_LEAK_SHAPED_DUMP}",
        evidence=[Evidence(event_id="researcher", quote=_LEAK_SHAPED_DUMP, field="lost_content")],
        detector="D2",
    )


def test_terminal_renderer_never_leaks_the_secret():
    result = MergeResult(loop_findings=[], corruption_candidates=[_hypothesis_with_secret()])
    out = render_terminal(result)
    assert "nvapi-FAKEkeyForTestingOnly1234567890ABCxyz" not in out
    assert "[REDACTED:nvidia_key]" in out


def test_json_renderer_never_leaks_the_secret():
    result = MergeResult(loop_findings=[], corruption_candidates=[_hypothesis_with_secret()])
    report = render_json(result)
    dumped = report.model_dump_json()
    assert "nvapi-FAKEkeyForTestingOnly1234567890ABCxyz" not in dumped
    assert "[REDACTED:nvidia_key]" in dumped
