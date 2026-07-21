from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage

SCHEMA_ID = "langgraph-task-spans-v1"

_TASK_INPUT_KEY = "gen_ai.task.input"
_TASK_OUTPUT_KEY = "gen_ai.task.output"
_TASK_STATUS_KEY = "gen_ai.task.status"
_EXECUTE_TASK_RE = re.compile(r"^execute_task (\S+)$")


def detect(span: dict) -> bool:
    """True for a LangGraph node's task-level span: named 'execute_task
    <node>' (any node-naming convention -- unlike schema_v1's LLM-call rows,
    no '_node' suffix is assumed) and carrying gen_ai.task.input or
    gen_ai.task.output with valid state-dict payloads (not command lists).

    Name-gated, not just attribute-gated like schema_v1.detect: the
    aggregate 'LangGraph.workflow' span (the whole-graph invocation) ALSO
    carries gen_ai.task.input/output -- the whole-graph input/output, not
    one node's. Attribute-only gating would misread it as a node execution.
    'goto' spans (langgraph.command.source_node/goto_node) are excluded by
    the same name gate -- this row deliberately does not read them (see
    plan's Global Constraints: measured unnecessary for this substrate).

    Week 5's addressed-transfer substrate returns state dicts; Week 1's
    LangGraph has some nodes returning command lists (e.g. route_after_*).
    We only match valid state-dict payloads: outputs must be a dict (or
    outputs.update must be a dict for Command wrappers), not a list."""
    name = span.get("name") or ""
    if not _EXECUTE_TASK_RE.match(name):
        return False
    keys = {a["key"] for a in span.get("attributes", [])}
    if _TASK_INPUT_KEY not in keys and _TASK_OUTPUT_KEY not in keys:
        return False

    # Check if output payload is valid (dict, not list or scalar)
    attrs = _attrs_by_key(span)
    if _TASK_OUTPUT_KEY in attrs:
        output_json = attrs[_TASK_OUTPUT_KEY]
        try:
            decoded = json.loads(output_json)
        except json.JSONDecodeError:
            return False
        # decoded itself must be a dict (not a list, string, number, or other scalar)
        if not isinstance(decoded, dict):
            return False
        outer = decoded.get("outputs")
        # outputs must be a dict (either direct state or Command envelope with .update)
        # Not a list (command list like [Send(...), ...]) or scalar (string like "output_node")
        if not isinstance(outer, dict):
            return False

    return True


def _attr_value(attr: dict) -> str:
    v = attr["value"]
    return str(v.get("stringValue", v.get("intValue", v.get("boolValue", v))))


def _attrs_by_key(span: dict) -> dict[str, str]:
    return {a["key"]: _attr_value(a) for a in span.get("attributes", [])}


def _task_payload(raw_json: str, direction: str) -> dict:
    """Extract a node's own state content from gen_ai.task.{input,output}.

    Input shape: {"inputs": {...state...}, "tags": [...], ...}.
    Output shape for a Command(goto=,update=)-returning node:
    {"outputs": {"graph": null, "update": {...state...}, "resume": null,
    "goto": "..."}, ...} -- the ADDRESSED payload is under .update, which is
    what this function returns. A node returning a plain dict (no Command,
    e.g. a terminal node) has output shape {"outputs": {...state...}, ...}
    directly -- no "update" key to unwrap, so the extracted dict is used
    as-is. Both shapes are handled by the same rule: unwrap "update" if
    present, else use the extracted dict as-is."""
    if not raw_json:
        return {}
    try:
        decoded = json.loads(raw_json)
    except json.JSONDecodeError:
        return {}
    outer = decoded.get(direction, {})
    if not isinstance(outer, dict):
        return {}
    if "update" in outer and isinstance(outer["update"], dict):
        return outer["update"]
    return outer


def derive_agent(span: dict) -> str | None:
    """Node name from the span's own name -- 'execute_task <node>' -- with a
    trailing '_node' suffix stripped for readability where present
    (langgraph_chain_inject.py's nodes end in '_node'; the command-probe
    stand's node_a/node_b/node_c do not -- both conventions are handled)."""
    m = _EXECUTE_TASK_RE.match(span.get("name") or "")
    if m is None:
        return None
    raw = m.group(1)
    return raw[:-5] if raw.endswith("_node") else raw


def _to_datetime(nanos: str) -> datetime:
    return datetime.fromtimestamp(int(nanos) / 1e9, tz=timezone.utc)


def build_event(span: dict, by_id: dict[str, dict], trace_id: str) -> Event | None:
    attrs = _attrs_by_key(span)
    if _TASK_INPUT_KEY not in attrs and _TASK_OUTPUT_KEY not in attrs:
        return None

    task_status = attrs.get(_TASK_STATUS_KEY)
    input_content = _task_payload(attrs.get(_TASK_INPUT_KEY, ""), "inputs")
    output_content = _task_payload(attrs.get(_TASK_OUTPUT_KEY, ""), "outputs")

    input_messages = (
        [PayloadMessage(role="state", content=json.dumps(input_content, sort_keys=True), is_json=True)]
        if input_content else []
    )
    output_messages = (
        [PayloadMessage(role="state", content=json.dumps(output_content, sort_keys=True), is_json=True)]
        if output_content else []
    )

    return Event(
        id=span["spanId"],
        trace_id=trace_id,
        parent_id=span.get("parentSpanId") or None,
        agent=derive_agent(span),
        kind=EventKind.DECISION,
        t_start=_to_datetime(span["startTimeUnixNano"]),
        t_end=_to_datetime(span["endTimeUnixNano"]),
        inputs=Payload(messages=input_messages),
        outputs=Payload(messages=output_messages),
        tokens_in=None,
        tokens_out=None,
        cost_usd=None,
        # An ABSENT status attribute is not a failure. detect() above gates on
        # gen_ai.task.input/output, never on gen_ai.task.status, so a span that
        # simply doesn't carry it used to land here as status="error" -- which
        # makes it a downstream-failure target for D2 (_is_failure reads
        # status != "ok") on no evidence at all. schema_v1 defaults the same
        # field to "ok" for the same reason. Only an explicitly-reported
        # non-success status is an error.
        status="ok" if task_status in (None, "success") else "error",
        attrs=attrs,
    )
