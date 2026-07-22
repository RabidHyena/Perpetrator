from __future__ import annotations

import pytest

from perpetrator.detectors import MergeResult
from perpetrator.detectors.candidates import candidate_id
from perpetrator.detectors.lost_requirements import LostRequirement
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


def test_corruption_candidate_without_deep_shows_neutral_deep_hint():
    result = MergeResult(loop_findings=[], corruption_candidates=[_corruption_hypothesis()])
    out = render_terminal(result, judge_verdicts=None)
    assert "CANDIDATE" in out
    assert "beryllium prism" in out
    # Judge demotion (Task 2): a neutral note, not an urging "Run --deep for
    # causal analysis." -- --deep is an optional extra, not a missing piece.
    assert "--deep (optional LLM ranking) was not run." in out
    assert "Run --deep for causal analysis" not in out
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
    assert "--deep (optional LLM ranking) was not run." not in out
    assert "[EXPERIMENTAL] judge rank 1" in out  # Task 2: judge output is explicitly marked experimental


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
    assert "[EXPERIMENTAL] Judge verdict for this run: decisive" in out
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
    assert "[EXPERIMENTAL] Failure boom_a (1 candidate) -- judge verdict: decisive" in out
    assert "Judge verdict for this run:" not in out  # that line is the single-group form only


def test_multi_group_without_deep_prints_failure_line_with_no_verdict_clause():
    candidate_a = _corruption_hypothesis_with_failure("src_a", "dst_a", "boom_a")
    candidate_b = _corruption_hypothesis_with_failure("src_b", "dst_b", "boom_b")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate_a, candidate_b])
    out = render_terminal(result, judge_verdicts=None)
    assert "Failure boom_a (1 candidate)" in out
    assert "Failure boom_b (1 candidate)" in out
    assert "judge verdict:" not in out
    assert "--deep (optional LLM ranking) was not run." in out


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


# --- Task 2: deterministic lost-requirements section, per failure group ---

def test_group_with_traced_requirements_renders_the_section():
    candidate = _corruption_hypothesis_with_failure("sa", "architect", "boom")
    requirements = [
        LostRequirement(
            identifier="stopwords.py", drop_count=11,
            first_drop_candidate_id="sa->architect", first_drop_from_agent="sa", first_drop_to_agent="architect",
        ),
    ]
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate])
    out = render_terminal(result, lost_requirements=[requirements])
    assert "Lost requirements (deterministic)" in out
    assert "stopwords.py" in out
    assert "dropped on 11 handoff(s); first at sa -> architect" in out
    assert "Failure text names no identifiers to trace." not in out


def test_lost_requirement_row_separates_a_long_identifier_from_the_rest_of_the_line():
    """Review finding (Minor): {identifier:<20} only PADS a short string; a
    field already >=20 chars gets no padding at all, so a bare
    pad-then-literal-text format glues the identifier straight onto
    "dropped..." with zero separator. Reviewer-confirmed real trigger: a
    redacted identifier ("[REDACTED:nvidia_key]") is 21 chars."""
    long_identifier = "a_very_long_snake_case_identifier_name"
    assert len(long_identifier) >= 20
    requirements = [
        LostRequirement(
            identifier=long_identifier, drop_count=3,
            first_drop_candidate_id="sa->architect", first_drop_from_agent="sa", first_drop_to_agent="architect",
        ),
    ]
    candidate = _corruption_hypothesis_with_failure("sa", "architect", "boom")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate])
    out = render_terminal(result, lost_requirements=[requirements])
    assert f"{long_identifier} dropped on 3 handoff(s)" in out
    assert f"{long_identifier}dropped" not in out


def test_group_with_no_traced_identifiers_renders_the_honest_line():
    candidate = _corruption_hypothesis_with_failure("sa", "architect", "boom")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate])
    out = render_terminal(result, lost_requirements=[[]])
    assert "Lost requirements (deterministic)" in out
    assert "Failure text names no identifiers to trace." in out


def test_lost_requirements_omitted_entirely_renders_the_same_honest_line_as_an_empty_result():
    """lost_requirements=None (a caller that never ran the tracing pass) must
    render identically to an explicit empty list per group -- the tracing
    rule genuinely has no other "off" state to distinguish (pairing.py's
    align_lost_requirements_with_groups)."""
    candidate = _corruption_hypothesis_with_failure("sa", "architect", "boom")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate])
    out = render_terminal(result, lost_requirements=None)
    assert "Failure text names no identifiers to trace." in out


def test_lost_requirements_with_unresolvable_agent_renders_honestly_not_the_literal_none():
    candidate = _corruption_hypothesis_with_failure("sa", "architect", "boom")
    requirements = [
        LostRequirement(
            identifier="cli.py", drop_count=1,
            first_drop_candidate_id="ghost->architect", first_drop_from_agent=None, first_drop_to_agent="architect",
        ),
    ]
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate])
    out = render_terminal(result, lost_requirements=[requirements])
    assert "first at (unknown) -> architect" in out
    assert "first at None ->" not in out


def test_lost_requirements_count_mismatch_raises_value_error_naming_both_counts():
    candidate_a = _corruption_hypothesis_with_failure("src_a", "dst_a", "boom_a")
    candidate_b = _corruption_hypothesis_with_failure("src_b", "dst_b", "boom_b")
    result = MergeResult(loop_findings=[], corruption_candidates=[candidate_a, candidate_b])
    with pytest.raises(ValueError, match="1.*2|2.*1"):
        render_terminal(result, lost_requirements=[[]])
