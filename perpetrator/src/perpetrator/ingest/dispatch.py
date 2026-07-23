from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import orjson

from perpetrator.models import Event
from perpetrator.ingest import schema_v1, schema_langgraph_task

# Version matrix (spec 4.1) — ordered list of (detect, build_event) pairs.
# Add a new row by appending here; existing rows are never modified for a
# new schema version. schema_v1 is LLM-call spans (Week 1); schema_langgraph_task
# is LangGraph node task spans without LLM messages (Week 5, spec 3.6's
# addressed-transfer substrate).
_SCHEMA_ROWS = [
    (schema_v1.detect, schema_v1.build_event),
    (schema_langgraph_task.detect, schema_langgraph_task.build_event),
]


@dataclass
class ParseResult:
    events: list[Event] = field(default_factory=list)
    skipped: int = 0
    warnings: list[str] = field(default_factory=list)


def _load_spans(path: Path) -> list[dict]:
    """Both shapes an OTLP export arrives in: ONE JSON document (which a
    formatter or an editor may have spread over many lines) and JSONL (one
    document per line). The whole-file attempt comes first because a
    single-line JSONL file is a valid document either way -- so this only
    changes the multi-line-document case, which used to die on line 2 with a
    raw orjson traceback out of `perp analyze`. A file that is neither raises
    ValueError, which cli.py turns into a parameter error rather than a stack
    trace."""
    text = path.read_text(encoding="utf-8")
    try:
        payloads = [orjson.loads(text)]
    except orjson.JSONDecodeError:
        payloads = []
        for number, line in enumerate(text.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                payloads.append(orjson.loads(line))
            except orjson.JSONDecodeError as exc:
                raise ValueError(
                    f"{path}: not one JSON document, and line {number} is not valid JSONL either ({exc})"
                ) from exc

    spans = []
    for payload in payloads:
        if not isinstance(payload, dict):
            raise ValueError(f"{path}: expected an OTLP object with 'resourceSpans', got {type(payload).__name__}")
        for resource_span in payload.get("resourceSpans", []):
            for scope_span in resource_span.get("scopeSpans", []):
                spans.extend(scope_span.get("spans", []))
    return spans


def parse_trace_file(path: Path) -> ParseResult:
    result = ParseResult()
    spans = _load_spans(path)
    # A span with no spanId cannot be indexed (or become an Event — the schema
    # rows index span["spanId"] and fail inside the per-span protection below);
    # excluding it here keeps that malformation per-span instead of fatal.
    by_id = {s["spanId"]: s for s in spans if "spanId" in s}

    for span in spans:
        trace_id = span.get("traceId", "")
        matched = False
        for detect, build in _SCHEMA_ROWS:
            if detect(span):
                matched = True
                try:
                    event = build(span, by_id, trace_id)
                except Exception as exc:
                    result.skipped += 1
                    result.warnings.append(f"span {span.get('spanId')} raised {exc!r} while building Event")
                    break
                if event is not None:
                    result.events.append(event)
                else:
                    result.skipped += 1
                    result.warnings.append(f"span {span.get('spanId')} matched a schema row but produced no Event")
                break
        if not matched:
            # Spans with no gen_ai content (e.g. plain structural spans like
            # 'noob_run', 'ba_node') are not LLM-call Events under this parser
            # yet — not an error, just not represented as an Event kind here.
            continue

    return result
