from __future__ import annotations

import pytest

from perpetrator.detectors import MergeResult
from perpetrator.detectors.candidates import candidate_id
from perpetrator.models import Evidence, JudgedCandidate, JudgeVerdict, RootCauseHypothesis
from perpetrator.report.json_report import REPORT_SCHEMA_VERSION, ReportJSON, render_json
from perpetrator.report.terminal import render_terminal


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
    assert result.judge_verdicts == []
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
    result = render_json(
        MergeResult(loop_findings=[], corruption_candidates=[candidate]), judge_verdicts=[verdict]
    )
    assert result.judge_ran is True
    assert len(result.judge_verdicts) == 1
    assert result.judge_verdicts[0].decisive is True
    assert result.judge_verdicts[0].model == "nvidia/llama-3.3-nemotron-super-49b-v1.5"
    # This candidate carries no status/outcome Evidence, so its group key is None.
    assert result.judge_verdicts[0].failure_event_id is None
    # Judge demotion (Task 2): every judge_verdicts entry is explicitly
    # marked experimental -- there is no other way for one to exist.
    assert result.judge_verdicts[0].experimental is True
    assert result.corruption_candidates[0].judged.reasoning == "causal"


def test_json_schema_version_is_3_and_one_group_report_per_failure():
    failure_a = Evidence(event_id="fail_a", quote="status=fail", field="outcome")
    failure_b = Evidence(event_id="fail_b", quote="status=fail", field="outcome")
    candidate_a = RootCauseHypothesis(
        chain=["src_a", "dst_a", "fail_a"], failure_type="context_corruption", confidence=0.5,
        narrative="n", evidence=[failure_a], detector="D2",
    )
    candidate_b = RootCauseHypothesis(
        chain=["src_b", "dst_b", "fail_b"], failure_type="context_corruption", confidence=0.5,
        narrative="n", evidence=[failure_b], detector="D2",
    )
    verdict_a = JudgeVerdict(ranked=[], decisive=False, abstention_reason="a", model="m")
    verdict_b = JudgeVerdict(ranked=[], decisive=False, abstention_reason="b", model="m")

    result = render_json(
        MergeResult(loop_findings=[], corruption_candidates=[candidate_a, candidate_b]),
        judge_verdicts=[verdict_a, verdict_b],
    )
    assert result.schema_version == 3
    assert len(result.judge_verdicts) == 2
    assert result.judge_verdicts[0].failure_event_id == "fail_a"
    assert result.judge_verdicts[1].failure_event_id == "fail_b"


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


def _corruption_hypothesis_with_failure(source: str, recipient: str, failure: str) -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=[source, recipient, failure],
        failure_type="context_corruption",
        confidence=0.6,
        narrative=f"Handoff {source}->{recipient} lost content.",
        evidence=[
            Evidence(event_id=source, quote="the lost part", field="lost_content"),
            Evidence(event_id=failure, quote="status=fail", field="outcome"),
        ],
        detector="D2",
    )


def test_verdict_count_mismatch_raises_value_error_naming_both_counts():
    """Review finding 1: render_json used to zip(groups, verdicts), which
    silently drops the trailing group when verdicts is shorter -- and
    judge_ran stayed True, so a consumer had no way to tell a group's
    verdict was quietly dropped from a group that was never judged."""
    candidate_a = _corruption_hypothesis_with_failure("src_a", "dst_a", "boom_a")
    candidate_b = _corruption_hypothesis_with_failure("src_b", "dst_b", "boom_b")
    verdict_a = JudgeVerdict(ranked=[], decisive=True, model="m")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate_a, candidate_b])
    with pytest.raises(ValueError, match="1.*2|2.*1"):
        render_json(result, judge_verdicts=[verdict_a])


def test_verdict_ranking_a_candidate_outside_its_own_group_is_not_honoured():
    """Review finding 3: render_json used to merge every verdict's .ranked
    into one candidate_id -> JudgedCandidate map before pairing, so a
    verdict that (by judge error) named a candidate_id from a DIFFERENT
    group would still get honoured here -- while terminal.py, which pairs
    each group against only its own verdict, would correctly show that
    candidate as unranked. The two renderers must not disagree about the
    same input; the per-group reading is correct because verdicts[i] is
    documented (cli.py's _run_judge) to be group[i]'s own verdict only."""
    candidate_a = _corruption_hypothesis_with_failure("src_a", "dst_a", "boom_a")
    candidate_b = _corruption_hypothesis_with_failure("src_b", "dst_b", "boom_b")
    verdict_a = JudgeVerdict(
        ranked=[
            JudgedCandidate(
                candidate_id="src_b->dst_b", rank=1, semantic_relevance=0.9, reasoning="leaked from group a"
            )
        ],
        decisive=True,
        model="m",
    )
    verdict_b = JudgeVerdict(ranked=[], decisive=False, abstention_reason="ambiguous", model="m")
    result = render_json(
        MergeResult(loop_findings=[], corruption_candidates=[candidate_a, candidate_b]),
        judge_verdicts=[verdict_a, verdict_b],
    )
    candidate_b_report = next(
        r for r in result.corruption_candidates if r.candidate.chain[:2] == ["src_b", "dst_b"]
    )
    assert candidate_b_report.judged is None


def test_candidates_sharing_a_candidate_id_across_different_groups_each_get_their_own_groups_judged_entry():
    """Fix 1: render_json used to key pairs_by_id on candidate_id alone,
    across ALL groups. Two candidates that were not merged (merge_hypotheses'
    Jaccard threshold keeps them separate) can still share the same
    chain[0]->chain[1] handoff while reaching DIFFERENT failures -- the last
    group processed in the dict comprehension silently overwrote the first
    candidate's judged entry with the wrong group's verdict. Both groups
    here rank their own candidate (non-empty .ranked, unlike every other
    multi-group test in this file), so the id collision actually exercises
    per-candidate pairing instead of being masked by an always-empty
    ranked list."""
    candidate_shared_a = _corruption_hypothesis_with_failure("src", "dst", "boom_a")
    candidate_unranked = _corruption_hypothesis_with_failure("other", "other2", "boom_a")
    candidate_shared_b = _corruption_hypothesis_with_failure("src", "dst", "boom_b")
    assert candidate_id(candidate_shared_a) == candidate_id(candidate_shared_b) == "src->dst"

    verdict_a = JudgeVerdict(
        ranked=[JudgedCandidate(candidate_id="src->dst", rank=1, semantic_relevance=0.9, reasoning="from group A")],
        decisive=True,
        model="m",
    )
    verdict_b = JudgeVerdict(
        ranked=[JudgedCandidate(candidate_id="src->dst", rank=1, semantic_relevance=0.4, reasoning="from group B")],
        decisive=True,
        model="m",
    )
    merge_result = MergeResult(
        loop_findings=[], corruption_candidates=[candidate_shared_a, candidate_unranked, candidate_shared_b]
    )

    result = render_json(merge_result, judge_verdicts=[verdict_a, verdict_b])

    assert result.corruption_candidates[0].judged is not None
    assert result.corruption_candidates[0].judged.reasoning == "from group A"
    assert result.corruption_candidates[1].judged is None
    assert result.corruption_candidates[2].judged is not None
    assert result.corruption_candidates[2].judged.reasoning == "from group B"

    # terminal.py already pairs per group (it never went through an
    # id-keyed dict); JSON must agree with it about which candidate is
    # judged and which is not, and by which group's reasoning.
    terminal_out = render_terminal(merge_result, judge_verdicts=[verdict_a, verdict_b])
    assert terminal_out.index("from group A") < terminal_out.index("did not evaluate this specific candidate")
    assert terminal_out.index("did not evaluate this specific candidate") < terminal_out.index("from group B")


# --- Task 2: schema 3 -- per-group lost_requirements, always present ---

def test_lost_requirements_field_carries_one_entry_per_group_mirroring_lost_requirement():
    from perpetrator.detectors.lost_requirements import LostRequirement

    candidate = _corruption_hypothesis_with_failure("sa", "architect", "boom")
    requirements = [
        LostRequirement(
            identifier="stopwords.py", drop_count=11,
            first_drop_candidate_id="sa->architect", first_drop_from_agent="sa", first_drop_to_agent="architect",
        ),
    ]
    result = render_json(
        MergeResult(loop_findings=[], corruption_candidates=[candidate]), lost_requirements=[requirements],
    )
    assert len(result.lost_requirements) == 1
    group_report = result.lost_requirements[0]
    assert group_report.failure_event_id == "boom"
    assert len(group_report.lost_requirements) == 1
    req = group_report.lost_requirements[0]
    assert req.identifier == "stopwords.py"
    assert req.drop_count == 11
    assert req.first_drop_candidate_id == "sa->architect"
    assert req.first_drop_from_agent == "sa"
    assert req.first_drop_to_agent == "architect"


def test_lost_requirements_present_even_when_deep_never_ran():
    """Unlike judge_verdicts (empty when --deep never ran), lost_requirements
    is deterministic and runs on the default path -- it must carry a real
    entry (an empty list, honestly) even with judge_verdicts=None."""
    candidate = _corruption_hypothesis_with_failure("sa", "architect", "boom")
    result = render_json(MergeResult(loop_findings=[], corruption_candidates=[candidate]))
    assert result.judge_ran is False
    assert len(result.lost_requirements) == 1
    assert result.lost_requirements[0].failure_event_id == "boom"
    assert result.lost_requirements[0].lost_requirements == []


def test_lost_requirements_count_mismatch_raises_value_error_naming_both_counts():
    candidate_a = _corruption_hypothesis_with_failure("src_a", "dst_a", "boom_a")
    candidate_b = _corruption_hypothesis_with_failure("src_b", "dst_b", "boom_b")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate_a, candidate_b])
    with pytest.raises(ValueError, match="1.*2|2.*1"):
        render_json(result, lost_requirements=[[]])
