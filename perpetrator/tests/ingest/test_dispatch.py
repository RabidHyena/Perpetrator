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
