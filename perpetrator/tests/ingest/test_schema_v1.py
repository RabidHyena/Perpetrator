from perpetrator.ingest.schema_v1 import _validate_token_field, derive_agent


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
