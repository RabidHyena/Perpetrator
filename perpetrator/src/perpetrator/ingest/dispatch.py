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
    spans = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        payload = orjson.loads(line)
        for resource_span in payload.get("resourceSpans", []):
            for scope_span in resource_span.get("scopeSpans", []):
                spans.extend(scope_span.get("spans", []))
    return spans


def parse_trace_file(path: Path) -> ParseResult:
    result = ParseResult()
    spans = _load_spans(path)
    by_id = {s["spanId"]: s for s in spans}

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
