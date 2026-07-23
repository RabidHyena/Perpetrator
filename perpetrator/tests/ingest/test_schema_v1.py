from perpetrator.ingest.schema_v1 import _validate_token_field, build_event, derive_agent


def _llm_span(finish_reasons_value: dict) -> dict:
    """Minimal schema_v1 LLM-call span with a configurable
    gen_ai.response.finish_reasons attribute value."""
    return {
        "spanId": "llm1",
        "parentSpanId": None,
        "name": "RetryingChatOpenAI.chat",
        "startTimeUnixNano": "1000000000",
        "endTimeUnixNano": "2000000000",
        "attributes": [
            {"key": "gen_ai.input.messages", "value": {"stringValue": "[]"}},
            {"key": "gen_ai.response.finish_reasons", "value": finish_reasons_value},
        ],
    }


def test_finish_reasons_array_error_sets_status_error():
    # OpenLLMetry emits finish_reasons as an OTLP arrayValue, the shape every
    # corpus trace and fixture actually carries.
    span = _llm_span({"arrayValue": {"values": [{"stringValue": "error"}]}})
    event = build_event(span, {}, "t1")
    assert event is not None
    assert event.status == "error"


def test_finish_reasons_array_stop_sets_status_ok():
    span = _llm_span({"arrayValue": {"values": [{"stringValue": "stop"}]}})
    event = build_event(span, {}, "t1")
    assert event is not None
    assert event.status == "ok"


def test_finish_reasons_plain_string_error_still_recognized():
    # Defensive: a non-array stringValue "error" (the shape the old equality
    # check assumed) must keep working.
    span = _llm_span({"stringValue": "error"})
    event = build_event(span, {}, "t1")
    assert event is not None
    assert event.status == "error"


def test_validate_token_field_flags_implausible_output():
    # Week 1 finding: run-1-todo.json reported output_tokens=1,179,015 against max_tokens=16384.
    value, unreliable = _validate_token_field("1179015", "16384")
    assert value == 1179015
    assert unreliable is True


def test_validate_token_field_accepts_plausible_value():
    value, unreliable = _validate_token_field("481", "16384")
    assert value == 481
    assert unreliable is False


def test_derive_agent_from_execute_task_ancestor():
    by_id = {
        "parent1": {"spanId": "parent1", "name": "execute_task ba_node", "parentSpanId": "root"},
        "root": {"spanId": "root", "name": "noob_run", "parentSpanId": None},
    }
    llm_span = {"spanId": "llm1", "name": "RetryingChatOpenAI.chat", "parentSpanId": "parent1"}
    assert derive_agent(llm_span, by_id) == "ba"
