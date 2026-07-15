from __future__ import annotations

import re
from typing import Literal

from perpetrator.models import Event

_TRIGGERS_ATTR = "traceloop.association.properties.langgraph_triggers"
_DISPATCH_MARKER = "__pregel_push"

_PATH_ATTR = "traceloop.association.properties.langgraph_path"
_DISPATCH_INDEX_PATTERN = re.compile(r"'__pregel_push'\},\s*\{'stringValue': '(\d+)'")


def langgraph_control_transfer_policy(event: Event) -> Literal["cycle_back", "dispatch", "linear"] | None:
    """LangGraph-engine-level adapter (NOT NoOB-application-specific --
    this reads an attribute LangGraph's own Pregel runtime emits on every
    node execution, present on ANY LangGraph-based system, not just NoOB).

    Distinguishes fan-out dispatch (Send()-based parallel siblings, NEVER a
    genuine repeat of the same call -- see PERPETRATOR_SPEC.md 4.5) from
    everything else. Honest measurement boundary: LangGraph's Pregel engine
    renders BOTH a plain unconditional add_edge() transition AND a
    conditional add_conditional_edges() routing decision identically as
    "branch:to:<target>" in this attribute -- there is no way to tell
    "first-ever linear call" apart from "genuine cycle-back retry" from
    this attribute alone. This policy does NOT guess between them: it
    returns None (no opinion) for every branch:to: case, and only ever
    claims "dispatch" when it has unambiguous evidence (__pregel_push).
    D1 (LoopDetector) only needs to exclude "dispatch" from repeat
    candidacy, so this partial claim is sufficient without inventing an
    unverified cycle_back/linear split."""
    triggers = event.attrs.get(_TRIGGERS_ATTR, "")
    if _DISPATCH_MARKER in triggers:
        return "dispatch"
    return None


def langgraph_dispatch_index_policy(event: Event) -> int | None:
    """LangGraph-engine-level adapter, sibling of langgraph_control_transfer_policy
    -- reads the SAME family of Pregel-runtime attributes (langgraph_path
    this time, not langgraph_triggers), present on any LangGraph system
    instrumented via Traceloop/OpenLLMetry, not NoOB-specific.

    For a Send()-dispatched (fan-out) node execution, langgraph_path encodes
    the numeric sibling index within that dispatch batch (e.g. the 3rd
    parallel Send() target gets index 2) -- this maps 1:1, in dispatch
    order, to the position within whatever list the dispatching node's
    routing function iterated over to build its Send() calls (verified
    against Project NoOB's route_after_architect/route_after_fixer, spec
    4.2). Returns None for non-dispatch events (no index exists) or if the
    attribute doesn't match the expected pattern -- never guesses."""
    path_attr = event.attrs.get(_PATH_ATTR, "")
    match = _DISPATCH_INDEX_PATTERN.search(path_attr)
    if match is None:
        return None
    return int(match.group(1))
