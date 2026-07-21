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
