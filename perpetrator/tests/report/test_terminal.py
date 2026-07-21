from __future__ import annotations

import pytest

from perpetrator.detectors import MergeResult
from perpetrator.detectors.candidates import candidate_id
from perpetrator.models import Evidence, JudgedCandidate, JudgeVerdict, RootCauseHypothesis
from perpetrator.report.terminal import render_terminal


def _loop_hypothesis(failure_type: str = "loop") -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=["a", "b", "a"],
        failure_type=failure_type,
        confidence=0.7,
        narrative="Agent 'writer' repeated the same call signature 3 times between t1 and t2.",
        evidence=[Evidence(event_id="a", quote="core signature", field="inputs")],
        detector="loop",
    )


def _corruption_hypothesis() -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=["researcher", "checker"],
        failure_type="context_corruption",
        confidence=0.82,
        narrative="Handoff researcher->checker transferred only 95% of content.",
        evidence=[Evidence(event_id="researcher", quote="beryllium prism", field="lost_content")],
        detector="D2",
    )


def test_empty_result_shows_explicit_no_problems_message():
    out = render_terminal(MergeResult(loop_findings=[], corruption_candidates=[]))
    assert "No problems found" in out


def test_loop_finding_is_tagged_deterministic():
    result = MergeResult(loop_findings=[_loop_hypothesis()], corruption_candidates=[])
    out = render_terminal(result)
    assert "DETERMINISTIC" in out
    assert "repeated the same call signature 3 times" in out


def test_merged_loop_corruption_is_not_tagged_deterministic():
    merged = _loop_hypothesis(failure_type="loop+context_corruption")
    result = MergeResult(loop_findings=[merged], corruption_candidates=[])
    out = render_terminal(result)
    assert "DETERMINISTIC" not in out
    assert "not a deterministic fact" in out


def test_corruption_candidate_without_deep_shows_run_deep_hint():
    result = MergeResult(loop_findings=[], corruption_candidates=[_corruption_hypothesis()])
    out = render_terminal(result, judge_verdicts=None)
    assert "CANDIDATE" in out
    assert "beryllium prism" in out
    assert "--deep not run" in out
    assert "judge rank" not in out  # no judge section at all when --deep never ran


def test_corruption_candidate_with_deep_shows_reasoning_and_caveat():
    candidate = _corruption_hypothesis()
    verdict = JudgeVerdict(
        ranked=[
            JudgedCandidate(
                candidate_id="researcher->checker",
                rank=1,
                semantic_relevance=1.0,
                reasoning="Explains the material composition gap causally.",
            )
        ],
        decisive=True,
    )
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate])
    out = render_terminal(result, judge_verdicts=[verdict])
    assert "Explains the material composition gap causally." in out
    assert "not a deterministic fact" in out
    assert "--deep not run" not in out


def test_corruption_candidate_unranked_by_a_run_deep():
    candidate = _corruption_hypothesis()
    verdict = JudgeVerdict(ranked=[], decisive=False, abstention_reason="ambiguous")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate])
    out = render_terminal(result, judge_verdicts=[verdict])
    assert "did not evaluate this specific candidate" in out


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


def test_single_group_renders_run_level_verdict_line_with_no_group_header():
    candidate = _corruption_hypothesis_with_failure("src", "recipient", "boom")
    verdict = JudgeVerdict(ranked=[], decisive=True, model="m")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate])
    out = render_terminal(result, judge_verdicts=[verdict])
    assert "Judge verdict for this run: decisive" in out
    assert "Failure boom" not in out  # single group never gets a group header


def test_multi_group_prints_a_failure_line_per_group_with_its_own_verdict():
    candidate_a = _corruption_hypothesis_with_failure("src_a", "dst_a", "boom_a")
    candidate_b = _corruption_hypothesis_with_failure("src_b", "dst_b", "boom_b")
    verdict_a = JudgeVerdict(ranked=[], decisive=True, model="m")
    verdict_b = JudgeVerdict(ranked=[], decisive=False, abstention_reason="ambiguous", model="m")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate_a, candidate_b])
    out = render_terminal(result, judge_verdicts=[verdict_a, verdict_b])
    assert "Failure boom_a (1 candidate) -- judge verdict: decisive" in out
    assert "Failure boom_b (1 candidate) -- judge verdict: not decisive: ambiguous" in out
    assert "Judge verdict for this run:" not in out  # that line is the single-group form only


def test_multi_group_without_deep_prints_failure_line_with_no_verdict_clause():
    candidate_a = _corruption_hypothesis_with_failure("src_a", "dst_a", "boom_a")
    candidate_b = _corruption_hypothesis_with_failure("src_b", "dst_b", "boom_b")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate_a, candidate_b])
    out = render_terminal(result, judge_verdicts=None)
    assert "Failure boom_a (1 candidate)" in out
    assert "Failure boom_b (1 candidate)" in out
    assert "judge verdict:" not in out
    assert "--deep not run" in out


def test_handoff_line_names_the_recipient_not_the_downstream_failure():
    """D2 builds chain = [source] + path(recipient -> failure), so on any chain
    longer than two the last element is the FAILURE, not the handoff's
    recipient. Printing chain[-1] there mislabelled every candidate on every
    real trace with an indirect failure."""
    candidate = _corruption_hypothesis().model_copy(
        update={"chain": ["researcher", "checker", "reviewer", "final_qa"]}
    )
    out = render_terminal(MergeResult(loop_findings=[], corruption_candidates=[candidate]))
    assert "handoff: researcher -> checker" in out
    assert "handoff: researcher -> final_qa" not in out


def test_handoff_line_agrees_with_the_id_the_judge_verdict_is_paired_on():
    candidate = _corruption_hypothesis().model_copy(
        update={"chain": ["researcher", "checker", "reviewer", "final_qa"]}
    )
    out = render_terminal(MergeResult(loop_findings=[], corruption_candidates=[candidate]))
    source, _, target = candidate_id(candidate).partition("->")
    assert f"handoff: {source} -> {target}" in out


def test_verdict_count_mismatch_raises_value_error_naming_both_counts():
    """Review finding 1: verdicts shorter than groups used to raise a bare
    IndexError -- correct in that it fails loudly, but the message said
    nothing about why. A caller debugging this needs both counts."""
    candidate_a = _corruption_hypothesis_with_failure("src_a", "dst_a", "boom_a")
    candidate_b = _corruption_hypothesis_with_failure("src_b", "dst_b", "boom_b")
    verdict_a = JudgeVerdict(ranked=[], decisive=True, model="m")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate_a, candidate_b])
    with pytest.raises(ValueError, match="1.*2|2.*1"):
        render_terminal(result, judge_verdicts=[verdict_a])


def test_none_group_renders_a_readable_label_not_the_literal_none():
    """Review finding 2: failure_event_id_of returns None for a candidate
    with no status/outcome Evidence (a hypothetical third-party detector's
    output, per detectors/candidates.py). The group header used to print
    the Python literal "None"."""
    candidate_no_failure = _corruption_hypothesis()  # no status/outcome evidence -> group key None
    candidate_with_failure = _corruption_hypothesis_with_failure("src_b", "dst_b", "boom_b")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate_no_failure, candidate_with_failure])
    out = render_terminal(result, judge_verdicts=None)
    assert "Failure None (" not in out
    assert "Failure boom_b (1 candidate)" in out


def test_group_header_pluralizes_candidate_count():
    candidate_a = _corruption_hypothesis_with_failure("src_a", "dst_a", "boom")
    candidate_b = _corruption_hypothesis_with_failure("src_c", "dst_c", "boom")
    other_group = _corruption_hypothesis_with_failure("src_z", "dst_z", "other")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate_a, candidate_b, other_group])
    out = render_terminal(result, judge_verdicts=None)
    assert "Failure boom (2 candidates)" in out
    assert "Failure other (1 candidate)" in out


def test_verdict_ranking_a_candidate_outside_its_own_group_is_not_honoured():
    """Review finding 3: verdicts[i] is documented (cli.py's _run_judge) to
    be group[i]'s own verdict. If a verdict's .ranked names a candidate_id
    that actually belongs to a different group -- a judge error -- that
    candidate must render as unranked by ITS OWN group's verdict, not pick
    up the stray ranking. Honouring a mismatched id would silently
    misattribute a judge's reasoning to a candidate the judge never saw."""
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
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate_a, candidate_b])
    out = render_terminal(result, judge_verdicts=[verdict_a, verdict_b])
    assert "leaked from group a" not in out
    assert "did not evaluate this specific candidate" in out
