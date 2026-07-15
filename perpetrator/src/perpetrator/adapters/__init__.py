from __future__ import annotations

from typing import Callable

from perpetrator.models import Event

OutcomePolicy = Callable[[Event], "str | None"]


def apply_outcome_policy(events: list[Event], policy: OutcomePolicy) -> list[Event]:
    """Generic, framework-agnostic post-parse enrichment (spec 3.1/4.5
    amendment): populates Event.outcome from an EXPLICIT, caller-supplied
    policy. This function is core; individual policies (perpetrator.adapters.noob
    etc.) are framework-specific examples, never invoked automatically by
    Ingest or any detector -- see the Week 4 plan's "Point 1" design section
    for why a generic content heuristic was rejected."""
    return [e.model_copy(update={"outcome": policy(e)}) for e in events]


ControlTransferPolicy = Callable[[Event], "str | None"]


def apply_control_transfer_policy(events: list[Event], policy: ControlTransferPolicy) -> list[Event]:
    """Generic, framework-agnostic post-parse enrichment: populates
    Event.control_transfer from an EXPLICIT, caller-supplied policy. Mirrors
    apply_outcome_policy exactly -- this function is core; individual
    policies (perpetrator.adapters.langgraph etc.) are framework-specific
    examples, never invoked automatically by Ingest or any detector."""
    return [e.model_copy(update={"control_transfer": policy(e)}) for e in events]


DispatchIndexPolicy = Callable[[Event], "int | None"]


def apply_dispatch_index_policy(events: list[Event], policy: DispatchIndexPolicy) -> list[Event]:
    """Generic, framework-agnostic post-parse enrichment: populates
    Event.dispatch_index from an EXPLICIT, caller-supplied policy. Mirrors
    apply_outcome_policy/apply_control_transfer_policy exactly -- this
    function is core; individual policies (perpetrator.adapters.langgraph
    etc.) are framework-specific examples, never invoked automatically by
    Ingest or any detector."""
    return [e.model_copy(update={"dispatch_index": policy(e)}) for e in events]


__all__ = [
    "OutcomePolicy",
    "apply_outcome_policy",
    "ControlTransferPolicy",
    "apply_control_transfer_policy",
    "DispatchIndexPolicy",
    "apply_dispatch_index_policy",
]
