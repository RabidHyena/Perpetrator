from __future__ import annotations

import json
from collections import Counter

from perpetrator.models import Event, Handoff, LossReport
from perpetrator.suppression import BackgroundIndex

_MIN_VALUE_LEN = 3


def _flatten_json_values(obj: object) -> list[str]:
    """Recursively collect every string leaf value in a decoded JSON structure."""
    values: list[str] = []
    if isinstance(obj, dict):
        for v in obj.values():
            values.extend(_flatten_json_values(v))
    elif isinstance(obj, list):
        for item in obj:
            values.extend(_flatten_json_values(item))
    elif isinstance(obj, str) and len(obj) >= _MIN_VALUE_LEN:
        values.append(obj)
    return values


def _significant_values(field_values: list[str]) -> list[str]:
    """IDF-style filter (same idea as Suppression's shingle frequency, applied
    to structured field values): a value repeated across multiple entries
    within THIS SAME decoded output is generic filler, not distinctive --
    empirically the shortest, most common such value in real NoOB output is
    "none" (6 occurrences across 5 real file_manifest entries in
    week2-run-1-todo.json), which is shorter than some genuinely distinctive
    values (e.g. the 6-char path "app.js") -- so a length threshold alone
    cannot separate them. Only globally-unique-within-this-output values are
    used as match candidates."""
    counts = Counter(field_values)
    return [v for v in field_values if counts[v] == 1]


def match_structured(a: Event, b: Event, background: BackgroundIndex) -> Handoff | None:
    """If A's output contains a JSON message, check whether its decoded,
    significant (non-repeated-within-this-output) field values are present
    as exact substrings in B's input (after background subtraction). Returns
    a Handoff (mode='structured') if at least one significant field matched,
    else None (spec 4.2 point 3, Week 1's 37/37-field finding)."""
    json_message = next((m for m in a.outputs.messages if m.is_json), None)
    if json_message is None:
        return None
    try:
        decoded = json.loads(json_message.content)
    except json.JSONDecodeError:
        return None

    field_values = _flatten_json_values(decoded)
    significant = _significant_values(field_values)
    if not significant:
        return None

    b_variable = background.strip_background(b.inputs.flat_text())
    matched = [v for v in significant if v in b_variable]
    if not matched:
        return None

    lost_fields = [v for v in significant if v not in matched]
    fraction = len(matched) / len(significant)
    confidence = min(0.95, 0.5 + 0.45 * fraction)
    truncated_involved = a.outputs.truncated_at_capture or b.inputs.truncated_at_capture

    return Handoff(
        from_event_id=a.id,
        to_event_id=b.id,
        carried_content="; ".join(matched)[:2000],
        mode="structured",
        confidence=confidence,
        loss_report=LossReport(
            fraction_transferred=fraction,
            lost_fields=lost_fields[:20],
            truncated_at_capture_involved=truncated_involved,
        ),
    )
