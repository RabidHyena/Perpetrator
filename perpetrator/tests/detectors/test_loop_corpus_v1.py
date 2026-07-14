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

# The other 4 code_fixer_loop_truncated-labeled traces show only a single
# qa visit and a single code_fixer visit -- no repeated signature to find in
# the repeat-relevant agents. Without the langgraph control_transfer policy,
# these traces ALSO used to false-positive on file_generator's parallel
# fan-out (measured during Task 8: 0/14 corpus traces were exempt -- see
# loop-threshold-calibration.md's "Task 8 validation finding" section for
# the full investigation). Applying langgraph_control_transfer_policy excludes
# dispatch-triggered (fan-out) visits from repeat candidacy entirely (spec
# 3.1, 4.5), so LoopDetector correctly reports nothing on these traces.
SINGLE_ENTRY_LOOP_LABELED_TRACES = [
    "week2-run-2-bookmarks.json", "week2-run-5-mdsite.json",
    "week2-run-6-urlshort.json", "week2-run-10-jobqueue.json",
]

# The corpus's one legitimate, successfully-completed multi-round trace
# (max_iterations=2 config override, pipeline_exit_code=0). Structurally
# identical at N=2 (qa containment 0.9) to the true pathological cases --
# LoopDetector WILL fire here too, but at the lowest confidence band, by
# EXPLICIT product decision (plan's "Point 3"), not by accident.
LEGITIMATE_FORCED_COMPLETION_TRACE = "week2-fix-4-wordcount-inject.json"


def _detect(trace_file: str):
    result = parse_trace_file(CORPUS / trace_file)
    events = apply_control_transfer_policy(result.events, langgraph_control_transfer_policy)
    handoffs = extract_handoffs(events)
    graph = build_graph(events, handoffs)
    return LoopDetector().detect(graph)


def test_fires_on_traces_with_a_genuine_two_round_repeat():
    for trace_file in REPEAT_TRACES:
        hyps = _detect(trace_file)
        assert hyps, f"expected a loop hypothesis on {trace_file}"


def test_does_not_fire_on_single_entry_loop_labeled_traces():
    for trace_file in SINGLE_ENTRY_LOOP_LABELED_TRACES:
        hyps = _detect(trace_file)
        assert hyps == [], (
            f"{trace_file} only shows a single node-visit per agent (verified during design) -- "
            "a hit here would mean the node-visit grouping or clustering regressed"
        )


def test_fires_at_low_confidence_on_the_legitimate_forced_completion_trace():
    hyps = _detect(LEGITIMATE_FORCED_COMPLETION_TRACE)
    assert hyps, "expected the known N=2 hit on the forced-completion trace (explicit product decision, plan's Point 3)"
    assert all(h.confidence <= 0.4 for h in hyps), (
        "the forced-completion trace must land in the lowest confidence band -- "
        "this is the documented threshold-calibration limitation, not a bug"
    )
