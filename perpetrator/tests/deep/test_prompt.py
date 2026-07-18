from perpetrator.deep.prompt import build_judge_prompt
from perpetrator.models import Evidence, RootCauseHypothesis


def _candidate(cid: str, lost: str) -> RootCauseHypothesis:
    return RootCauseHypothesis(
        chain=[f"{cid}_from", f"{cid}_to", "fail"],
        failure_type="context_corruption",
        confidence=0.5,
        narrative=f"handoff {cid}",
        evidence=[
            Evidence(event_id=f"{cid}_from", quote="carried stuff", field="outputs"),
            Evidence(event_id=f"{cid}_from", quote=lost, field="lost_content"),
            Evidence(event_id="fail", quote="status=ok outcome=failure", field="outcome"),
        ],
        detector="context_corruption",
    )


def test_prompt_contains_every_candidates_lost_content_and_a_stable_id():
    candidates = [_candidate("c1", "AUTH SPEC: bearer tokens required"), _candidate("c2", "COLOR: buttons are blue")]

    prompt = build_judge_prompt(candidates, failure_description="QA: optical section incomplete, material unspecified")

    assert "AUTH SPEC: bearer tokens required" in prompt
    assert "COLOR: buttons are blue" in prompt
    assert "c1_from" in prompt and "c2_from" in prompt
    assert "optical section incomplete" in prompt


def test_prompt_is_deterministic_for_the_same_input():
    candidates = [_candidate("c1", "x" * 30), _candidate("c2", "y" * 30)]
    assert build_judge_prompt(candidates, failure_description="f") == build_judge_prompt(candidates, failure_description="f")


def test_prompt_permits_an_ambiguous_answer():
    prompt = build_judge_prompt([_candidate("c1", "z" * 30)], failure_description="f")
    assert "decisive" in prompt
