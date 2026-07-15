from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.adapters.langgraph import (
    langgraph_control_transfer_policy,
    langgraph_dispatch_index_policy,
)

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"

TRACE = "week2-fix-4-wordcount-inject.json"


def test_dispatch_events_get_a_non_none_index_and_non_dispatch_events_get_none():
    """On the killer-demo trace, every raw event dispatched via Send()
    (control_transfer == 'dispatch', i.e. file_generator fan-out targets)
    must receive a concrete numeric sibling index from langgraph_path;
    every event reached via a branch trigger (control_transfer is None --
    sa/architect/qa/code_fixer/reflect) has no dispatch index and must
    return None. Zero exceptions expected (spec 4.2)."""
    result = parse_trace_file(CORPUS / TRACE)

    dispatch_seen = False
    for event in result.events:
        control_transfer = langgraph_control_transfer_policy(event)
        dispatch_index = langgraph_dispatch_index_policy(event)
        if control_transfer == "dispatch":
            dispatch_seen = True
            assert dispatch_index is not None, (
                f"{event.id} (agent={event.agent}) is Send()-dispatched but got no "
                f"dispatch_index from langgraph_path"
            )
            assert dispatch_index >= 0
        elif control_transfer is None:
            assert dispatch_index is None, (
                f"{event.id} (agent={event.agent}) is not dispatch (control_transfer=None) "
                f"but got a dispatch_index of {dispatch_index}"
            )

    assert dispatch_seen, "no dispatch events found in the trace -- test would be vacuous"
