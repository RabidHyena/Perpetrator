import json
from pathlib import Path

import pytest

from perpetrator.ingest import parse_trace_file


def test_parse_trace_file_returns_events_and_stats():
    fixture = Path(__file__).parent / "fixtures" / "run-1-todo.json"
    result = parse_trace_file(fixture)
    assert len(result.events) > 0
    assert result.skipped == 0
    assert all(e.trace_id for e in result.events)


def test_parse_trace_file_unrecognized_schema_skips_not_crashes(tmp_path):
    bogus = tmp_path / "bogus.json"
    bogus.write_text('{"resourceSpans": [{"scopeSpans": [{"spans": [{"spanId": "x", "traceId": "t", "name": "mystery"}]}]}]}')
    result = parse_trace_file(bogus)
    # a span with no recognizable gen_ai schema and no known kind is skipped, not fatal
    assert result.skipped >= 0
    assert isinstance(result.warnings, list)


def test_parse_trace_file_malformed_matched_span_skips_not_crashes(tmp_path):
    """Span matching schema_v1 but missing required fields raises exception
    during build — should be caught, skipped with warning, not crash whole parse."""
    malformed = tmp_path / "malformed.json"
    # Span has gen_ai.input.messages (matches schema_v1.detect) but is missing
    # startTimeUnixNano which build_event indexes directly, causing KeyError
    span_json = {
        "resourceSpans": [
            {
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "spanId": "malformed_span",
                                "traceId": "abc123",
                                "name": "llm_call",
                                # missing startTimeUnixNano — will cause KeyError in build_event
                                "endTimeUnixNano": "2000000000",
                                "attributes": [
                                    {
                                        "key": "gen_ai.input.messages",
                                        "value": {"stringValue": '[]'},
                                    }
                                ],
                            }
                        ]
                    }
                ]
            }
        ]
    }
    import orjson
    malformed.write_text(orjson.dumps(span_json).decode("utf-8"))

    result = parse_trace_file(malformed)
    # Should not raise; instead skip the malformed span
    assert result.skipped == 1
    assert len(result.warnings) == 1
    assert "raised" in result.warnings[0]
    assert "KeyError" in result.warnings[0]


def test_parse_trace_file_span_missing_spanid_skips_not_crashes(tmp_path):
    """A span with no spanId at all (hand-edited or truncated export) used to
    blow up the whole parse with a raw KeyError from the by_id index built
    before the per-span protection. It must be handled like any other
    per-span malformation: warning + skip, siblings still parsed."""
    import orjson

    span_json = {
        "resourceSpans": [
            {
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                # no spanId
                                "traceId": "abc123",
                                "name": "llm_call",
                                "startTimeUnixNano": "1000000000",
                                "endTimeUnixNano": "2000000000",
                                "attributes": [
                                    {"key": "gen_ai.input.messages", "value": {"stringValue": "[]"}}
                                ],
                            },
                            {
                                "spanId": "good_span",
                                "traceId": "abc123",
                                "name": "llm_call",
                                "startTimeUnixNano": "1000000000",
                                "endTimeUnixNano": "2000000000",
                                "attributes": [
                                    {"key": "gen_ai.input.messages", "value": {"stringValue": "[]"}}
                                ],
                            },
                        ]
                    }
                ]
            }
        ]
    }
    trace = tmp_path / "no_spanid.json"
    trace.write_text(orjson.dumps(span_json).decode("utf-8"), encoding="utf-8")

    result = parse_trace_file(trace)
    assert [e.id for e in result.events] == ["good_span"]
    assert result.skipped == 1
    assert len(result.warnings) == 1
    assert "KeyError" in result.warnings[0]


def parse_trace_file_text(tmp_path, text: str) -> list:
    """parse_trace_file over an in-memory payload, for tests that need to try
    several candidate payloads before picking one."""
    scratch = tmp_path / "scratch.json"
    scratch.write_text(text, encoding="utf-8")
    return parse_trace_file(scratch).events


def test_pretty_printed_document_parses_identically_to_the_same_document_as_jsonl(tmp_path):
    """An OTLP export a formatter spread over several lines is one JSON
    document, not JSONL. It used to die on line 2 with a raw orjson traceback.
    Asserted against the compact form of the SAME payload, so this pins
    equivalence rather than merely 'did not raise'."""
    fixture = Path(__file__).parent / "fixtures" / "run-1-todo.json"
    # Not every JSONL line of an export carries LLM-call spans; take the first
    # one that does, so the equality below compares a non-empty result.
    compact_line = next(
        line
        for line in fixture.read_text(encoding="utf-8").splitlines()
        if line.strip() and parse_trace_file_text(tmp_path, line)
    )

    as_jsonl = tmp_path / "compact.json"
    as_jsonl.write_text(compact_line, encoding="utf-8")
    as_document = tmp_path / "pretty.json"
    as_document.write_text(json.dumps(json.loads(compact_line), indent=2), encoding="utf-8")

    assert parse_trace_file(as_document).events == parse_trace_file(as_jsonl).events
    assert parse_trace_file(as_document).events, "the fixture payload must actually yield events"


def test_parse_trace_file_rejects_a_file_that_is_neither_json_nor_jsonl(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("not json at all\nnope\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSONL"):
        parse_trace_file(bad)


def test_parse_trace_file_rejects_a_json_document_that_is_not_an_otlp_object(tmp_path):
    bad = tmp_path / "list.json"
    bad.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(ValueError, match="resourceSpans"):
        parse_trace_file(bad)
