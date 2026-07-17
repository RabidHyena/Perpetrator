from __future__ import annotations

from typing import Callable

from perpetrator.models import Event, TransferMechanics

OutcomePolicy = Callable[[Event], "str | None"]


def apply_outcome_policy(events: list[Event], policy: OutcomePolicy) -> list[Event]:
    """Generic, framework-agnostic post-parse enrichment (spec 3.1/4.5
    amendment): populates Event.outcome from an EXPLICIT, caller-supplied
    policy. This function is core; individual policies (perpetrator.adapters.noob
    etc.) are framework-specific examples, never invoked automatically by
    Ingest or any detector -- see the Week 4 plan's "Point 1" design section
    for why a generic content heuristic was rejected."""
    return [e.model_copy(update={"outcome": policy(e)}) for e in events]


TransferPolicy = Callable[[Event], TransferMechanics]


def apply_transfer_policy(events: list[Event], policy: TransferPolicy) -> list[Event]:
    """Generic, framework-agnostic post-parse enrichment: populates
    Event.transfer from an EXPLICIT, caller-supplied policy. This function is
    core; individual policies (perpetrator.adapters.langgraph etc.) are
    framework-specific examples, never invoked automatically by Ingest or any
    detector.

    One call, not two: control_transfer and dispatch_index are one concept
    (spec 3.6, TransferMechanics) recovered from one family of engine
    attributes, so a policy that knows how to read one always knows how to
    read the other. Splitting them into two applies (Week 4) made every call
    site restate the same framework choice twice, with no way to express
    "this framework's transfer mechanics" as a single thing.

    Kept SEPARATE from apply_outcome_policy on purpose: outcome is an
    application-level fact (NoOB's tester.py), transfer is an engine-level
    one (any LangGraph app gets it free). Bundling them would force a
    LangGraph user who is not NoOB to take NoOB's outcome policy -- exactly
    the boundary spec 3.1 draws between .langgraph and .noob.
    """
    return [e.model_copy(update={"transfer": policy(e)}) for e in events]


__all__ = ["OutcomePolicy", "apply_outcome_policy", "TransferPolicy", "apply_transfer_policy"]
