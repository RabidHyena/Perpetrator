from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel


class EventKind(StrEnum):
    LLM_CALL = "llm_call"
    TOOL_CALL = "tool_call"
    RETRIEVAL = "retrieval"
    DECISION = "decision"
    ERROR = "error"


class PayloadMessage(BaseModel):
    """One message within a Payload, preserving role/content boundaries.

    Extraction/Suppression (Week 3) operate on message boundaries directly —
    e.g. "variable part = last user message, template = system message" — so
    flattening to one string at Ingest time would destroy information Week 3
    needs and can't recover without re-parsing raw attrs (which would break
    the version-matrix's encapsulation). is_json flags whether THIS message's
    content parses as JSON — not the whole Payload, since only some messages
    in a conversation are ever JSON.
    """

    role: str
    content: str
    is_json: bool = False


class Payload(BaseModel):
    """A side (inputs or outputs) of an Event, as an ordered list of messages."""

    messages: list[PayloadMessage] = []
    truncated_at_capture: bool = False

    def flat_text(self) -> str:
        """Concatenated content of every message, in order — for callers that
        only need a flat string (e.g. text-mode Extraction's block-diff)."""
        return "".join(m.content for m in self.messages)


class Event(BaseModel):
    id: str
    trace_id: str
    parent_id: str | None
    agent: str | None
    kind: EventKind
    t_start: datetime
    t_end: datetime
    inputs: Payload
    outputs: Payload
    tokens_in: int | None
    tokens_out: int | None
    tokens_unreliable: bool = False
    cost_usd: float | None
    status: str
    attrs: dict[str, str] = {}
