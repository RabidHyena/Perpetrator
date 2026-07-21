"""Tests the OFFLINE part of datasets/noob-corpus-v1/measure_judge_top1.py:
its ground-truth rule and the --dry-run path (no LLM call, no API key).

The script lives in datasets/, which has no __init__.py / package structure
(it holds one-off corpus scripts, not library code -- see
verify_fault_inject.py, analyze_batch.py alongside it) and is not part of
the perpetrator package, so it's not import-able by dotted name. Loaded by
path via importlib instead of turning datasets/ into a package, which
would be a bigger footprint than this one test needs."""
from __future__ import annotations

import importlib.util
import io
from contextlib import redirect_stdout
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[2] / "datasets" / "noob-corpus-v1" / "measure_judge_top1.py"


def _load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("measure_judge_top1", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ground_truth_rule_finds_exactly_one_candidate_on_the_injection_trace():
    module = _load_module()
    candidates, _groups, events_by_id = module._run_pipeline()

    assert candidates, "sanity: the pipeline really ran and D2 produced candidates"

    matches = module._ground_truth_candidates(candidates, events_by_id)

    assert len(matches) == 1, (
        f"ground-truth rule must isolate exactly one candidate, found {len(matches)} -- "
        "an ambiguous ground truth would invalidate the P1 measurement"
    )


def test_dry_run_reports_the_single_ground_truth_candidate_and_exits_zero():
    module = _load_module()

    out = io.StringIO()
    with redirect_stdout(out):
        exit_code = module.main(["--dry-run"])

    output = out.getvalue()
    assert exit_code == 0
    assert "Ground truth: candidate_id=" in output
    assert "Group sizes:" in output
    assert "stopping before the judge call" in output


def test_top1_line_uses_nr_token_when_the_judge_never_ranks_the_ground_truth(monkeypatch):
    """A judge that abstains, or that ranks a group without ever mentioning
    the ground-truth candidate_id, must not produce a numeric out-of-range
    rank (the old group_size + 1 sentinel, e.g. "20/19") -- that reads as a
    real, if poor, rank to anyone who hasn't read this script. It must
    render as the literal "NR" token instead. No LLM call is made: _run_judge
    is replaced before main() ever imports the real one."""
    from perpetrator.models import JudgeVerdict

    module = _load_module()
    candidates, groups, events_by_id = module._run_pipeline()
    gt = module._ground_truth_candidates(candidates, events_by_id)[0]
    gt_failure_id = module.failure_event_id_of(gt)
    group_index = next(i for i, (fid, _) in enumerate(groups) if fid == gt_failure_id)
    group_size = len(groups[group_index][1])

    def fake_run_judge(candidates, provider, base_url, model, key_env):
        # One empty (abstained) verdict per failure group, matching
        # perpetrator.cli._run_judge's return shape -- none ranks anything,
        # so the ground-truth candidate is unranked in every group.
        return [JudgeVerdict(ranked=[], decisive=False) for _ in groups]

    monkeypatch.setattr("perpetrator.cli._run_judge", fake_run_judge)

    out = io.StringIO()
    with redirect_stdout(out):
        exit_code = module.main([])

    output = out.getvalue()
    assert exit_code == 0
    assert f"TOP1: miss rank=NR/{group_size} decisive=False" in output
    assert f"rank={group_size + 1}/" not in output


def test_diagnostic_block_reports_a_partial_ranking_that_still_hits(monkeypatch):
    """A judge that returns FEWER entries than its group holds (ignoring the
    prompt's "Rank every candidate" instruction) but still ranks the ground
    truth first: the per-group line must show returned < candidates, with
    every returned id correctly counted as in-group (none hallucinated),
    and the TOP1 line must still read a plain hit -- the diagnostic block is
    additive and must not change it."""
    from perpetrator.models import JudgedCandidate, JudgeVerdict

    module = _load_module()
    candidates, groups, events_by_id = module._run_pipeline()
    gt = module._ground_truth_candidates(candidates, events_by_id)[0]
    gt_id = module.candidate_id(gt)
    gt_failure_id = module.failure_event_id_of(gt)
    group_index = next(i for i, (fid, _) in enumerate(groups) if fid == gt_failure_id)
    gt_group = groups[group_index][1]
    group_size = len(gt_group)
    other_id = next(module.candidate_id(c) for c in gt_group if module.candidate_id(c) != gt_id)

    def fake_run_judge(candidates, provider, base_url, model, key_env):
        verdicts = []
        for i, _ in enumerate(groups):
            if i == group_index:
                verdicts.append(
                    JudgeVerdict(
                        ranked=[
                            JudgedCandidate(candidate_id=gt_id, rank=1, semantic_relevance=0.9, reasoning="gt reasoning"),
                            JudgedCandidate(candidate_id=other_id, rank=2, semantic_relevance=0.5, reasoning="other reasoning"),
                        ],
                        decisive=True,
                    )
                )
            else:
                verdicts.append(JudgeVerdict(ranked=[], decisive=False, abstention_reason="not exercised by this test"))
        return verdicts

    monkeypatch.setattr("perpetrator.cli._run_judge", fake_run_judge)

    out = io.StringIO()
    with redirect_stdout(out):
        exit_code = module.main([])

    output = out.getvalue()
    assert exit_code == 0
    assert f"TOP1: hit rank=1/{group_size} decisive=True" in output
    assert (
        f"Group {gt_failure_id}: candidates={group_size} returned=2 in-group=2 hallucinated=0 "
        "decisive=True abstention_reason=None" in output
    )
    assert f"RANKED: 2/{group_size} in-group=2 hallucinated=0" in output
    assert "<-- GROUND TRUTH" in output


def test_diagnostic_block_counts_a_hallucinated_id_separately_from_in_group(monkeypatch):
    """A judge that echoes a candidate_id which does not belong to this
    failure group at all (hallucinated, or copied from the other group) must
    have that entry counted separately from in-group returns -- both in the
    per-group diagnostic line and the RANKED summary line."""
    from perpetrator.models import JudgedCandidate, JudgeVerdict

    module = _load_module()
    candidates, groups, events_by_id = module._run_pipeline()
    gt = module._ground_truth_candidates(candidates, events_by_id)[0]
    gt_id = module.candidate_id(gt)
    gt_failure_id = module.failure_event_id_of(gt)
    group_index = next(i for i, (fid, _) in enumerate(groups) if fid == gt_failure_id)
    gt_group = groups[group_index][1]
    group_size = len(gt_group)
    hallucinated_id = "no-such-event->does-not-exist"

    def fake_run_judge(candidates, provider, base_url, model, key_env):
        verdicts = []
        for i, _ in enumerate(groups):
            if i == group_index:
                verdicts.append(
                    JudgeVerdict(
                        ranked=[
                            JudgedCandidate(candidate_id=hallucinated_id, rank=1, semantic_relevance=0.7, reasoning="bogus"),
                            JudgedCandidate(candidate_id=gt_id, rank=2, semantic_relevance=0.6, reasoning="gt reasoning"),
                        ],
                        decisive=True,
                    )
                )
            else:
                verdicts.append(JudgeVerdict(ranked=[], decisive=False, abstention_reason="not exercised by this test"))
        return verdicts

    monkeypatch.setattr("perpetrator.cli._run_judge", fake_run_judge)

    out = io.StringIO()
    with redirect_stdout(out):
        exit_code = module.main([])

    output = out.getvalue()
    assert exit_code == 0
    assert f"TOP1: miss rank=2/{group_size} decisive=True" in output
    assert (
        f"Group {gt_failure_id}: candidates={group_size} returned=2 in-group=1 hallucinated=1 "
        "decisive=True abstention_reason=None" in output
    )
    assert f"RANKED: 2/{group_size} in-group=1 hallucinated=1" in output
    assert "<-- GROUND TRUTH" in output
    assert f"candidate_id={hallucinated_id}" in output
