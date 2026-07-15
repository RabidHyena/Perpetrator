from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.extraction import extract_handoffs
from perpetrator.adapters import apply_control_transfer_policy
from perpetrator.adapters.langgraph import langgraph_control_transfer_policy
from perpetrator.graph.builder import build_graph
from perpetrator.detectors.loop import LoopDetector

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"

# Grouped by node-visit (parent_id) and clustered by shingle containment,
# these 3 Corpus v1 traces show a genuine 2x repeat of a node's call
# signature -- measured directly (see research/week4/loop-threshold-calibration.md):
#   week2-run-3-wordcount.json:  qa repeats (containment 0.867), code_fixer repeats too
#   week2-run-8-expense.json:    qa repeats (containment 0.867), code_fixer repeats too
#   week2-run-7-kanban.json:     qa repeats (containment 0.922); code_fixer visited only
#                                 once (truncated before a 2nd fix attempt) -- the qa
#                                 repeat alone is enough to cross repeat_threshold=2
REPEAT_TRACES = ["week2-run-3-wordcount.json", "week2-run-8-expense.json", "week2-run-7-kanban.json"]

# All 9 traces below were, pre-fix, file_generator fan-out false positives
# (measured during Task 8: 0/14 corpus traces were exempt -- see
# loop-threshold-calibration.md's "Task 8 validation finding" section for
# the full investigation). Applying langgraph_control_transfer_policy excludes
# dispatch-triggered (fan-out) visits from repeat candidacy entirely (spec
# 3.1, 4.5), so LoopDetector correctly reports nothing on any of them --
# not because they share one label, but because none has a genuine repeated
# call signature outside file_generator's fan-out. Their manifest.json
# labels (research/week2/corpus/manifest.json) actually differ:
#   - code_fixer_loop_truncated: week2-run-2-bookmarks.json,
#     week2-run-5-mdsite.json, week2-run-6-urlshort.json,
#     week2-run-10-jobqueue.json -- single qa visit and single code_fixer
#     visit each, no repeated signature to find in the repeat-relevant agents.
#   - startup_timeout_truncated (RECLASSIFIED from code_fixer_loop_truncated):
#     week2-fix-1-bookmarks.json, week2-fix-2-wordcount.json -- timeout hit
#     during the initial single-pass phase, before/barely into code_fixer.
#   - injected_defect_absorbed_stub_qa (negative control):
#     week2-fix-3-todo-inject.json -- injected defect had zero causal effect
#     (stub-QA auto-pass path never inspects the corrupted content).
#   - stub_qa_pass: week2-run-1-todo.json, week2-run-9-recipe.json --
#     stack_cat=static-web routed to QA's HTML-reference auto-pass fast path,
#     no real QA/code_fixer cycling ever entered.
NO_GENUINE_REPEAT_TRACES = [
    "week2-run-2-bookmarks.json", "week2-run-5-mdsite.json",
    "week2-run-6-urlshort.json", "week2-run-10-jobqueue.json",
    "week2-fix-1-bookmarks.json", "week2-fix-2-wordcount.json",
    "week2-fix-3-todo-inject.json", "week2-run-1-todo.json",
    "week2-run-9-recipe.json",
]

# The corpus's one legitimate, successfully-completed multi-round trace
# (max_iterations=2 config override, pipeline_exit_code=0). Structurally
# identical at N=2 (qa containment 0.9) to the true pathological cases --
# LoopDetector WILL fire here too, but at the lowest confidence band, by
# EXPLICIT product decision (plan's "Point 3"), not by accident.
LEGITIMATE_FORCED_COMPLETION_TRACE = "week2-fix-4-wordcount-inject.json"


def _detect(trace_file: str):
    result = parse_trace_file(CORPUS / trace_file)
    # D1 consumes only control_transfer -- outcome/dispatch_index are
    # intentionally omitted here since LoopDetector never reads either
    # field; see test_context_corruption_corpus_v1.py's _detect() for the
    # full three-policy pattern D2 needs.
    events = apply_control_transfer_policy(result.events, langgraph_control_transfer_policy)
    handoffs = extract_handoffs(events)
    graph = build_graph(events, handoffs)
    return LoopDetector().detect(graph)


def test_fires_on_traces_with_a_genuine_two_round_repeat():
    for trace_file in REPEAT_TRACES:
        hyps = _detect(trace_file)
        assert hyps, f"expected a loop hypothesis on {trace_file}"


def test_does_not_fire_on_traces_with_no_genuine_repeat():
    for trace_file in NO_GENUINE_REPEAT_TRACES:
        hyps = _detect(trace_file)
        assert hyps == [], (
            f"{trace_file} has no genuine repeated call signature outside file_generator's "
            "fan-out (verified during design) -- a hit here would mean the node-visit "
            "grouping, clustering, or dispatch filter regressed"
        )


def test_fires_at_low_confidence_on_the_legitimate_forced_completion_trace():
    hyps = _detect(LEGITIMATE_FORCED_COMPLETION_TRACE)
    assert hyps, "expected the known N=2 hit on the forced-completion trace (explicit product decision, plan's Point 3)"
    assert all(h.confidence <= 0.4 for h in hyps), (
        "the forced-completion trace must land in the lowest confidence band -- "
        "this is the documented threshold-calibration limitation, not a bug"
    )
