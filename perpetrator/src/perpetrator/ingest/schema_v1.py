from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage

SCHEMA_ID = "openllmetry-0.62.1-consolidated-json"

_INPUT_KEY = "gen_ai.input.messages"
_OUTPUT_KEY = "gen_ai.output.messages"
_SYSTEM_KEY = "gen_ai.system_instructions"
_EXECUTE_TASK_RE = re.compile(r"^execute_task (\S+)_node$")



def detect(span: dict) -> bool:
    """True if this span's attributes match the schema_v1 shape."""
    keys = {a["key"] for a in span.get("attributes", [])}
    return _INPUT_KEY in keys or _OUTPUT_KEY in keys


def _attr_value(attr: dict) -> str:
    v = attr["value"]
    return str(v.get("stringValue", v.get("intValue", v.get("boolValue", v))))


def _finish_reasons(span: dict) -> list[str]:
    """gen_ai.response.finish_reasons is an OTLP arrayValue (e.g. ["stop"]).
    _attr_value deliberately does NOT unwrap arrayValue — its str(dict)
    fallback shape is load-bearing elsewhere (the langgraph adapter's
    dispatch-index regex matches it) — so the reasons are parsed here from
    the raw span attribute instead."""
    for attr in span.get("attributes", []):
        if attr["key"] == "gen_ai.response.finish_reasons":
            v = attr["value"]
            if "arrayValue" in v:
                return [item.get("stringValue", "") for item in v["arrayValue"].get("values", [])]
            return [_attr_value(attr)]
    return []


def _attrs_by_key(span: dict) -> dict[str, str]:
    return {a["key"]: _attr_value(a) for a in span.get("attributes", [])}


def _looks_like_json(text: str) -> bool:
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return False
    try:
        json.loads(stripped)
        return True
    except json.JSONDecodeError:
        return False


def _parse_message_array(raw_json: str) -> list[PayloadMessage]:
    """Parse a gen_ai.{input,output}.messages JSON array (list of
    {role, parts: [{type, content}]}) into one PayloadMessage per message,
    preserving role and detecting per-message JSON content. Does NOT flatten —
    see Task 1's design decision (Payload.messages, not Payload.text)."""
    if not raw_json:
        return []
    try:
        messages = json.loads(raw_json)
    except json.JSONDecodeError:
        return [PayloadMessage(role="unknown", content=raw_json, is_json=False)]
    result = []
    for message in messages:
        content = "".join(
            part.get("content", "") for part in message.get("parts", []) if part.get("type") == "text"
        )
        result.append(
            PayloadMessage(role=message.get("role", "unknown"), content=content, is_json=_looks_like_json(content))
        )
    return result


def _parse_system_instructions(raw_json: str) -> PayloadMessage | None:
    """gen_ai.system_instructions is a list of {type, content} parts directly —
    unlike input/output.messages it has no role/parts wrapper. Treated as one
    'system'-role message. Reading this key directly (rather than going
    through the old Week 1 content_attrs() helper)
    fixes a documented Week 1 gap: that helper's hint-matching silently
    excluded gen_ai.system_instructions entirely."""
    if not raw_json:
        return None
    try:
        parts = json.loads(raw_json)
    except json.JSONDecodeError:
        return PayloadMessage(role="system", content=raw_json, is_json=False)
    content = "".join(p.get("content", "") for p in parts if p.get("type") == "text")
    return PayloadMessage(role="system", content=content, is_json=_looks_like_json(content))


def _to_datetime(nanos: str) -> datetime:
    return datetime.fromtimestamp(int(nanos) / 1e9, tz=timezone.utc)


def _validate_token_field(value: str | None, max_tokens: str | None) -> tuple[int | None, bool]:
    """Plausibility check per spec 2 / Week 1 finding: NVIDIA telemetry has
    reported output_tokens far exceeding the span's own max_tokens request —
    physically impossible. Returns (value_or_None, unreliable)."""
    if value is None:
        return None, False
    try:
        n = int(value)
    except ValueError:
        return None, True
    if max_tokens is not None:
        try:
            cap = int(max_tokens)
            if n > cap * 4:  # generous slack for multi-choice/retry accounting, not exact
                return n, True
        except ValueError:
            pass
    return n, False


def derive_agent(span: dict, by_id: dict[str, dict]) -> str | None:
    """LangGraph default (spec 3.5): if this span or its nearest ancestor is
    named 'execute_task <name>_node', agent = <name>. See Task 2's design note
    for why this doesn't walk parent->child (Week 1 found the agent-bearing
    span and the LLM-call span are siblings under execute_task, not nested)."""
    cur = span
    for _ in range(6):  # bounded walk — real traces are a handful of levels deep
        m = _EXECUTE_TASK_RE.match(cur.get("name") or "")
        if m:
            return m.group(1)
        parent_id = cur.get("parentSpanId")
        if not parent_id or parent_id not in by_id:
            break
        cur = by_id[parent_id]
    return None


def build_event(span: dict, by_id: dict[str, dict], trace_id: str) -> Event | None:
    attrs = _attrs_by_key(span)
    if _INPUT_KEY not in attrs and _OUTPUT_KEY not in attrs:
        return None  # not an LLM-call span under this schema row

    input_messages = _parse_message_array(attrs.get(_INPUT_KEY, ""))
    system_message = _parse_system_instructions(attrs.get(_SYSTEM_KEY, ""))
    if system_message is not None:
        input_messages = [system_message, *input_messages]
    output_messages = _parse_message_array(attrs.get(_OUTPUT_KEY, ""))

    tokens_in, in_unreliable = _validate_token_field(
        attrs.get("gen_ai.usage.input_tokens"), attrs.get("gen_ai.request.max_tokens")
    )
    tokens_out, out_unreliable = _validate_token_field(
        attrs.get("gen_ai.usage.output_tokens"), attrs.get("gen_ai.request.max_tokens")
    )

    return Event(
        id=span["spanId"],
        trace_id=trace_id,
        parent_id=span.get("parentSpanId") or None,
        agent=derive_agent(span, by_id),
        kind=EventKind.LLM_CALL,
        t_start=_to_datetime(span["startTimeUnixNano"]),
        t_end=_to_datetime(span["endTimeUnixNano"]),
        inputs=Payload(messages=input_messages),
        outputs=Payload(messages=output_messages),
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        tokens_unreliable=in_unreliable or out_unreliable,
        cost_usd=None,  # spec 2: cost math is downstream and must skip unreliable events
        status="error" if "error" in _finish_reasons(span) else "ok",
        attrs=attrs,
    )
