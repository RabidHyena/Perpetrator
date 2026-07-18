from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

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


class TransferMechanics(BaseModel):
    """How control and data reached this event: the addressing structure and
    the control-transfer type, both recovered from the framework's transfer
    mechanics (spec 3.6).

    These are ONE concept, not two fields that happen to sit together: both
    answer "how did this call get here", and both are recovered by ONE policy
    from ONE family of framework-engine attributes (for LangGraph:
    langgraph_triggers and langgraph_path, emitted by the Pregel runtime).
    They were introduced separately during Week 4 -- control_transfer to stop
    D1 firing on parallel fan-out, dispatch_index to stop D2 counting other
    siblings' records as "lost" -- and only afterwards turned out to be the
    same idea seen from two detectors.

    An empty TransferMechanics (both None) means "no opinion" -- the default
    until a caller explicitly applies a perpetrator.adapters policy. It never
    means "linear" or "not dispatched".

    Deliberately NOT part of this type: Event.outcome. That is a different
    axis -- outcome is "what happened", transfer is "how it arrived".
    """

    control_transfer: Literal["cycle_back", "dispatch", "linear"] | None = None
    dispatch_index: int | None = None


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
    outcome: Literal["success", "failure"] | None = None
    transfer: TransferMechanics = TransferMechanics()
    attrs: dict[str, str] = {}


class LossReport(BaseModel):
    """Completeness estimate for one found Handoff (spec 4.2 point 4).

    truncated_at_capture_involved mirrors Event.tokens_unreliable's pattern:
    never dropped, but downstream consumers (D2 in Week 4) must check it and
    exclude such handoffs from corruption verdicts -- spec 4.2 point 4:
    payloads flagged truncated_at_capture must not participate in the loss
    estimate, since capture-time truncation and handoff-caused loss are
    otherwise indistinguishable.

    lost_spans holds the contiguous runs of source content that did NOT reach
    the recipient (text mode) -- spec 4.2 point 4's "потерянные блоки", the
    half of the loss report that went unimplemented until Week 5. Recording
    only fraction_transferred answers "how much vanished" but not "what",
    and "what" is precisely the material a semantic consumer needs: the
    --deep judge (spec 3.3) compares the SEMANTICS of what was lost against
    what the downstream failure was about. Spans, not the raw fixed-size
    block tiles, because adjacent unmatched tiles are contiguous in the
    source and a bag of 20-char shards is not something meaning can be read
    from. Structured mode populates lost_fields instead; lost_sections
    (real markdown/structural sections) remains unimplemented.
    """

    fraction_transferred: float
    lost_fields: list[str] = []
    lost_sections: list[str] = []
    lost_spans: list[str] = []
    truncated_at_capture_involved: bool = False


class Handoff(BaseModel):
    """A found data_flow edge: Extraction's conclusion that a fragment of
    from_event's output is present in to_event's input (spec 3.2)."""

    from_event_id: str
    to_event_id: str
    carried_content: str
    mode: str  # "structured" | "text"
    confidence: float
    loss_report: LossReport


class Evidence(BaseModel):
    """A cited quote from a trace payload, addressed to a specific event
    (spec 3.4: "evidence обязателен... с адресами событий")."""

    event_id: str
    quote: str
    field: str


class RootCauseHypothesis(BaseModel):
    """A detector's conclusion (spec 3.4). confidence is the MIN over the
    chain's supporting evidence -- never a product -- so long chains aren't
    systematically penalized (spec 3.4's explicit rationale)."""

    chain: list[str]
    failure_type: str
    confidence: float
    narrative: str
    evidence: list[Evidence] = []
    detector: str


class JudgedCandidate(BaseModel):
    """One corruption candidate as ranked by the --deep LLM judge (spec 3.3)."""

    candidate_id: str
    rank: int
    semantic_relevance: float
    reasoning: str


class JudgeVerdict(BaseModel):
    """The --deep judge's answer over D2's candidate set (spec 3.3/4.5).

    A RANKING is the primitive, and `decisive` is the flagged special case --
    not the other way round. D2 is a deterministic candidate generator
    precisely because context corruption is relative/semantic. If the judge
    cannot isolate one either, that is a real finding about the trace (the
    corruption is semantically ambiguous), and this model must be able to
    say so: decisive=False with an abstention_reason. Forcing rank 1 into
    "the answer" would re-manufacture exactly the false certainty the
    unranked corruption_candidates set (spec 4.6) exists to avoid.
    """

    ranked: list[JudgedCandidate] = []
    decisive: bool = False
    abstention_reason: str | None = None
    model: str = ""
    cached: bool = False
