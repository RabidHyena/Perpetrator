from pathlib import Path

import pytest

from perpetrator.ingest import parse_trace_file

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("filename,expected_min_events", [
    ("run-1-todo.json", 12),        # Week 1: 12 successful LLM-call spans
    ("run-2-bookmarks.json", 13),   # Week 1: 13, timed out before QA
    ("run-3-wordcount.json", 10),   # Week 1: 10, timed out before QA
])
def test_parses_without_crashing(filename, expected_min_events):
    result = parse_trace_file(FIXTURES / filename)
    assert len(result.events) >= expected_min_events


def test_run1_flags_the_known_implausible_token_span():
    result = parse_trace_file(FIXTURES / "run-1-todo.json")
    flagged = [e for e in result.events if e.tokens_unreliable]
    assert len(flagged) >= 1, "run-1-todo.json is known to contain an implausible output_tokens value"


def test_agent_attribution_matches_known_node_types():
    # Week 1 findings.md: agents seen across run-1 were ba, sa, architect,
    # file_generator, memory, output, qa, reflect, sa, test_writer (9 of 10 —
    # code_fixer never exercised, see Task 5/6's corpus generation).
    result = parse_trace_file(FIXTURES / "run-1-todo.json")
    agents = {e.agent for e in result.events if e.agent}
    assert agents <= {
        "ba", "sa", "architect", "file_generator", "test_writer",
        "reflect", "qa", "code_fixer", "output", "memory",
    }
    assert "ba" in agents
    assert "architect" in agents


def test_reasoning_content_never_appears_in_attrs():
    # Week 1 finding (otel-attributes.md): reasoning_content is not captured
    # anywhere by this instrumentation version — the parser must not assume
    # it exists or silently fabricate it. gen_ai.response.finish_reasons is
    # the one legitimate key that substring-matches "reason" and must not
    # trip this check.
    result = parse_trace_file(FIXTURES / "run-1-todo.json")
    for e in result.events:
        assert all("reasoning" not in k.lower() for k in e.attrs if k != "gen_ai.response.finish_reasons")
