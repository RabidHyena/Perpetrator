from __future__ import annotations

import json
from pathlib import Path

CONTENT_KEY_HINTS = ("prompt", "completion", "content", "message")


def load_spans(path: Path) -> list[dict]:
    spans = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        payload = json.loads(line)
        for resource_span in payload.get("resourceSpans", []):
            for scope_span in resource_span.get("scopeSpans", []):
                spans.extend(scope_span.get("spans", []))
    return spans


def attr_value(attr: dict) -> str:
    v = attr["value"]
    return str(v.get("stringValue", v.get("intValue", v.get("boolValue", v))))


def content_attrs(span: dict) -> dict[str, str]:
    return {
        attr["key"]: attr_value(attr)
        for attr in span.get("attributes", [])
        if any(hint in attr["key"].lower() for hint in CONTENT_KEY_HINTS)
    }


def agent_of(span: dict) -> str | None:
    agent_attr = next((a for a in span.get("attributes", []) if a["key"] == "agent"), None)
    return attr_value(agent_attr) if agent_attr else None
