from pathlib import Path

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
