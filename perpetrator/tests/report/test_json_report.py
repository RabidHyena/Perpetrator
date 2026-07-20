from __future__ import annotations

from perpetrator.detectors import MergeResult
from perpetrator.models import Evidence, JudgedCandidate, JudgeVerdict, RootCauseHypothesis
from perpetrator.report.json_report import REPORT_SCHEMA_VERSION, ReportJSON, render_json


def _corruption_hypothesis() -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=["researcher", "checker"],
        failure_type="context_corruption",
        confidence=0.82,
        narrative="Handoff researcher->checker transferred only 95% of content.",
        evidence=[Evidence(event_id="researcher", quote="beryllium prism", field="lost_content")],
        detector="D2",
    )


def test_schema_version_present():
    result = render_json(MergeResult(loop_findings=[], corruption_candidates=[]))
    assert result.schema_version == REPORT_SCHEMA_VERSION


def test_no_deep_sets_judge_ran_false_and_no_judge_fields():
    candidate = _corruption_hypothesis()
    result = render_json(MergeResult(loop_findings=[], corruption_candidates=[candidate]))
    assert result.judge_ran is False
    assert result.judge_decisive is None
    assert result.corruption_candidates[0].judged is None
    assert result.corruption_candidates[0].candidate.chain == candidate.chain


def test_deep_populates_judge_fields_and_per_candidate_judged():
    candidate = _corruption_hypothesis()
    verdict = JudgeVerdict(
        ranked=[
            JudgedCandidate(
                candidate_id="researcher->checker", rank=1, semantic_relevance=1.0, reasoning="causal"
            )
        ],
        decisive=True,
        model="nvidia/llama-3.3-nemotron-super-49b-v1.5",
    )
    result = render_json(MergeResult(loop_findings=[], corruption_candidates=[candidate]), judge_verdict=verdict)
    assert result.judge_ran is True
    assert result.judge_decisive is True
    assert result.judge_model == "nvidia/llama-3.3-nemotron-super-49b-v1.5"
    assert result.corruption_candidates[0].judged.reasoning == "causal"


def test_loop_and_corruption_fields_stay_separate():
    loop_h = RootCauseHypothesis(
        chain=["a", "b"], failure_type="loop", confidence=0.5, narrative="loop", evidence=[], detector="loop"
    )
    corruption_h = _corruption_hypothesis()
    result = render_json(MergeResult(loop_findings=[loop_h], corruption_candidates=[corruption_h]))
    assert len(result.loop_findings) == 1
    assert len(result.corruption_candidates) == 1
    assert result.loop_findings[0].failure_type == "loop"


def test_schema_round_trips_through_json():
    candidate = _corruption_hypothesis()
    result = render_json(MergeResult(loop_findings=[], corruption_candidates=[candidate]))
    dumped = result.model_dump_json()
    restored = ReportJSON.model_validate_json(dumped)
    assert restored == result


def test_same_input_produces_byte_identical_json():
    # spec 5.2: same input + same config = byte-identical JSON.
    candidate = _corruption_hypothesis()
    merge_result = MergeResult(loop_findings=[], corruption_candidates=[candidate])
    first = render_json(merge_result).model_dump_json()
    second = render_json(merge_result).model_dump_json()
    assert first == second
