from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.adapters.langgraph import langgraph_transfer_policy
from perpetrator.detectors.loop import _group_node_visits

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"

CORPUS_FILES = [
    "week2-fix-1-bookmarks.json",
    "week2-fix-2-wordcount.json",
    "week2-fix-3-todo-inject.json",
    "week2-fix-4-wordcount-inject.json",
    "week2-run-1-todo.json",
    "week2-run-2-bookmarks.json",
    "week2-run-3-wordcount.json",
    "week2-run-4-tictactoe.json",
    "week2-run-5-mdsite.json",
    "week2-run-6-urlshort.json",
    "week2-run-7-kanban.json",
    "week2-run-8-expense.json",
    "week2-run-9-recipe.json",
    "week2-run-10-jobqueue.json",
]

# Agents that genuinely repeat (qa/code_fixer/reflect cycle-back) vs. the
# one agent that is ALWAYS parallel-dispatched via Send() (file_generator,
# both for the initial architect fan-out and code_fixer's fix-mode
# fan-out). Verified across all 14 Corpus v1 traces, 112 pairs, 0
# exceptions -- see PERPETRATOR_SPEC.md 4.5.
NEVER_DISPATCH_AGENTS = {"qa", "code_fixer", "reflect"}
ALWAYS_DISPATCH_AGENT = "file_generator"


def test_never_dispatch_agents_are_never_marked_dispatch_across_corpus_v1():
    for trace_file in CORPUS_FILES:
        result = parse_trace_file(CORPUS / trace_file)
        visits = _group_node_visits(result.events)
        for v in visits:
            if v.representative.agent in NEVER_DISPATCH_AGENTS:
                control_transfer = langgraph_transfer_policy(v.representative).control_transfer
                assert control_transfer != "dispatch", (
                    f"{trace_file}: visit {v.representative.id} (agent={v.representative.agent}) "
                    f"was marked 'dispatch' -- these agents are never fan-out-dispatched in Corpus v1"
                )


def test_file_generator_is_always_marked_dispatch_across_corpus_v1():
    for trace_file in CORPUS_FILES:
        result = parse_trace_file(CORPUS / trace_file)
        visits = _group_node_visits(result.events)
        for v in visits:
            if v.representative.agent == ALWAYS_DISPATCH_AGENT:
                control_transfer = langgraph_transfer_policy(v.representative).control_transfer
                assert control_transfer == "dispatch", (
                    f"{trace_file}: visit {v.representative.id} (agent=file_generator) "
                    f"was NOT marked 'dispatch' -- file_generator is never reached via a branch "
                    f"trigger anywhere in Corpus v1, it is always Send()-dispatched"
                )
