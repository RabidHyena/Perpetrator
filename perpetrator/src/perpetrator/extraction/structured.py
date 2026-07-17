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


def _is_list_of_records(value: object) -> bool:
    return isinstance(value, list) and len(value) > 0 and all(isinstance(item, dict) for item in value)


def _b_decoded_values_text(b: Event) -> str:
    """B's own decoded, flattened JSON field values -- real characters, not
    JSON-escaped ones -- for every one of B's input messages that is itself
    JSON. This is the other half of the A/B escape-mismatch fix: A's side
    (`_flatten_json_values(decoded)`) already yields real-character string
    leaves, so comparing them against B's still-encoded `flat_text()` can
    never find a value containing a character JSON would escape (embedded
    newline, non-ASCII), even when it genuinely transferred verbatim. B can
    have zero, one, or several is_json input messages mixed with plain-text
    ones (schema_v1's `_looks_like_json` flags any qualifying message, not
    just a single schema_langgraph_task-shaped one) -- decode and flatten
    each independently. A message flagged is_json that fails to parse is
    skipped defensively; ingest already guarantees is_json messages parse."""
    values: list[str] = []
    for m in b.inputs.messages:
        if not m.is_json:
            continue
        try:
            b_decoded = json.loads(m.content)
        except json.JSONDecodeError:
            continue
        values.extend(_flatten_json_values(b_decoded))
    return "".join(values)


def match_structured(a: Event, b: Event, background: BackgroundIndex, recipient_index: int | None = None) -> Handoff | None:
    """If A's output contains a JSON message, check whether its decoded,
    significant (non-repeated-within-this-output) field values are present
    as exact substrings in B's input (after background subtraction). Returns
    a Handoff (mode='structured') if at least one significant field matched,
    else None (spec 4.2 point 3, Week 1's 37/37-field finding).

    recipient_index (spec 4.2, v0.3 refinement): when B is a Send()-dispatched
    recipient (its Event.transfer.dispatch_index, populated via
    perpetrator.adapters.langgraph.langgraph_transfer_policy), A's
    output may be a broadcast whose single list-of-records field addresses
    each recipient by exactly ONE entry. Scoping the loss denominator to that
    one entry (plus all shared/broadcast fields) avoids counting OTHER
    siblings' records as "lost" for this recipient -- a category error, not
    real loss. Defaults to None, which reproduces the pre-refinement whole-
    output behavior byte-for-byte."""
    json_message = next((m for m in a.outputs.messages if m.is_json), None)
    if json_message is None:
        return None
    try:
        decoded = json.loads(json_message.content)
    except json.JSONDecodeError:
        return None

    if recipient_index is not None and isinstance(decoded, dict):
        list_fields = {k: v for k, v in decoded.items() if _is_list_of_records(v)}
        if len(list_fields) == 1:
            (list_key, records), = list_fields.items()
            if 0 <= recipient_index < len(records):
                # Recipient-scoped view (spec 4.2): a dispatch recipient is
                # only addressed by ONE record in the broadcast source's
                # list field, plus whatever ELSE the source sends (shared
                # context every dispatch sibling legitimately receives in
                # full). Comparing against the WHOLE list double-counts
                # every OTHER sibling's own content as "lost" for this
                # recipient -- a category error, not real information loss
                # (measured directly: architect->file_generator fan-out,
                # Week 4 Task 9 validation).
                decoded = {k: v for k, v in decoded.items() if k != list_key}
                decoded[list_key] = [records[recipient_index]]

    field_values = _flatten_json_values(decoded)
    significant = _significant_values(field_values)
    if not significant:
        return None

    b_variable = background.strip_background(b.inputs.flat_text())
    b_decoded_variable = background.strip_background(_b_decoded_values_text(b))
    matched = [v for v in significant if v in b_variable or v in b_decoded_variable]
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
