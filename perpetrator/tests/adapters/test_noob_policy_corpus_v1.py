import json
from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.adapters import apply_outcome_policy
from perpetrator.adapters.noob import noob_outcome_policy

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"

# Ground truth: does this trace's manifest.json entry describe a run that
# actually reached a real QA failure? Verified directly against every trace
# during design -- see the plan's "Point 1" section for the measurement.
EXPECT_FAILURE_SIGNAL = {
    "week2-fix-1-bookmarks.json": True,
    "week2-fix-2-wordcount.json": True,
    "week2-fix-3-todo-inject.json": False,  # negative control -- stub-QA never reads the corruption
    "week2-fix-4-wordcount-inject.json": True,  # the killer-demo trace
    "week2-run-1-todo.json": False,  # stub_qa_pass
    "week2-run-2-bookmarks.json": True,
    "week2-run-3-wordcount.json": True,
    "week2-run-4-tictactoe.json": False,  # hard_error -- died before QA, not a QA-content failure
    "week2-run-5-mdsite.json": True,
    "week2-run-6-urlshort.json": True,
    "week2-run-7-kanban.json": True,
    "week2-run-8-expense.json": True,
    "week2-run-9-recipe.json": False,  # stub_qa_pass
    "week2-run-10-jobqueue.json": True,
}


def test_noob_policy_matches_ground_truth_on_every_corpus_v1_trace():
    for trace_file, expect_failure in EXPECT_FAILURE_SIGNAL.items():
        result = parse_trace_file(CORPUS / trace_file)
        enriched = apply_outcome_policy(result.events, noob_outcome_policy)
        found_failure = any(e.outcome == "failure" for e in enriched)
        assert found_failure == expect_failure, f"{trace_file}: expected outcome=='failure' present={expect_failure}, got {found_failure}"


def test_noob_policy_never_returns_success():
    # this policy only knows how to recognize ONE specific failure shape --
    # it must never claim "success" (spec: outcome defaults to None, "no opinion")
    for trace_file in EXPECT_FAILURE_SIGNAL:
        result = parse_trace_file(CORPUS / trace_file)
        enriched = apply_outcome_policy(result.events, noob_outcome_policy)
        assert all(e.outcome != "success" for e in enriched)
