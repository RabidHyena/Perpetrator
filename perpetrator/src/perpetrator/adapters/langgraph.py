from __future__ import annotations

import re
from typing import Literal

from perpetrator.models import Event, TransferMechanics

_TRIGGERS_ATTR = "traceloop.association.properties.langgraph_triggers"
_DISPATCH_MARKER = "__pregel_push"

_PATH_ATTR = "traceloop.association.properties.langgraph_path"
_DISPATCH_INDEX_PATTERN = re.compile(r"'__pregel_push'\},\s*\{'stringValue': '(\d+)'")


def langgraph_transfer_policy(event: Event) -> TransferMechanics:
    """LangGraph-engine-level adapter (NOT NoOB-application-specific): reads
    attributes LangGraph's own Pregel runtime emits on every node execution,
    present on ANY LangGraph-based system.

    Recovers both halves of spec 3.6's TransferMechanics from the same
    attribute family:

    - control_transfer, from langgraph_triggers: distinguishes fan-out
      dispatch (Send()-based parallel siblings, NEVER a genuine repeat of the
      same call -- spec 4.5) from everything else. Honest measurement
      boundary: Pregel renders BOTH a plain add_edge() transition AND a
      conditional add_conditional_edges() routing decision identically as
      "branch:to:<target>" -- "first-ever linear call" and "genuine cycle-back
      retry" are indistinguishable from this attribute alone. This policy does
      NOT guess between them: it returns None (no opinion) for every
      branch:to: case, and claims "dispatch" only on unambiguous evidence
      (__pregel_push). D1 only needs "dispatch" excluded from repeat
      candidacy, so the partial claim suffices.
    - dispatch_index, from langgraph_path: for a Send()-dispatched node
      execution, the numeric sibling index within the dispatch batch (the 3rd
      parallel Send() target gets index 2) -- mapping 1:1, in dispatch order,
      to the position in whatever list the dispatching node's routing
      function iterated over (verified against NoOB's
      route_after_architect/route_after_fixer, spec 4.2). None for
      non-dispatch events (no index exists) or an unexpected attribute shape
      -- never guesses.
    """
    triggers = event.attrs.get(_TRIGGERS_ATTR, "")
    control: Literal["dispatch"] | None = "dispatch" if _DISPATCH_MARKER in triggers else None

    match = _DISPATCH_INDEX_PATTERN.search(event.attrs.get(_PATH_ATTR, ""))
    index = int(match.group(1)) if match is not None else None

    return TransferMechanics(control_transfer=control, dispatch_index=index)
