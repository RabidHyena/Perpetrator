from __future__ import annotations

from typing import Literal

from perpetrator.models import Event

_TRIGGERS_ATTR = "traceloop.association.properties.langgraph_triggers"
_DISPATCH_MARKER = "__pregel_push"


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
