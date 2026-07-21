from pathlib import Path

from perpetrator.ingest import parse_trace_file
from perpetrator.ingest.schema_langgraph_task import build_event, derive_agent, detect

CHAIN_INJECT_TRACE = Path(__file__).parent.parent / "fixtures" / "langgraph_chain_inject_trace.json"
COMMAND_PROBE_TRACE = Path(__file__).parent.parent / "fixtures" / "langgraph_command_trace.json"


def _span(name, attrs, span_id="s1", parent_id=None, start="1000000000", end="2000000000"):
    return {
        "spanId": span_id,
        "parentSpanId": parent_id,
        "traceId": "t1",
        "name": name,
        "startTimeUnixNano": start,
        "endTimeUnixNano": end,
        "attributes": [{"key": k, "value": {"stringValue": v}} for k, v in attrs.items()],
    }


def test_detect_matches_execute_task_span_with_task_output():
    span = _span("execute_task researcher_node", {"gen_ai.task.output": '{"outputs": {}}'})
    assert detect(span) is True


def test_detect_rejects_the_aggregate_workflow_span():
    # LangGraph.workflow ALSO carries gen_ai.task.input/output (the whole-graph
    # input/output) -- name-gating must exclude it, not just attribute-gating.
    span = _span("LangGraph.workflow", {"gen_ai.task.input": '{"inputs": {}}', "gen_ai.task.output": '{"outputs": {}}'})
    assert detect(span) is False


def test_detect_rejects_goto_spans():
    span = _span("goto checker_node", {"langgraph.command.source_node": "writer_node", "langgraph.command.goto_node": "checker_node"})
    assert detect(span) is False


def test_detect_rejects_llm_call_spans_with_different_attribute_vocabulary():
    span = _span("ChatOpenAI.chat", {"gen_ai.input.messages": "[]", "gen_ai.output.messages": "[]"})
    assert detect(span) is False


def test_detect_rejects_list_shaped_outputs():
    # Week 1's route_after_architect returns a list of Send/Redirect commands,
    # not a state dict. Must be rejected by payload-shape validation.
    span = _span("execute_task route_after_architect", {"gen_ai.task.output": '{"outputs": [{"type": "Send"}]}'})
    assert detect(span) is False


def test_detect_rejects_string_shaped_outputs():
    # Some nodes return a scalar string instead of a state dict.
    span = _span("execute_task route_after_qa", {"gen_ai.task.output": '{"outputs": "output_node"}'})
    assert detect(span) is False


def test_detect_rejects_non_dict_decoded_json_list():
    # If gen_ai.task.output is a bare list (not wrapped in {"outputs": ...}),
    # decoded would be a list, not a dict. Must not crash; must return False.
    span = _span("execute_task some_node", {"gen_ai.task.output": '[{"type": "Send"}]'})
    assert detect(span) is False


def test_detect_rejects_non_dict_decoded_json_string():
    # If gen_ai.task.output is a bare string (not wrapped in {"outputs": ...}),
    # decoded would be a string, not a dict. Must not crash; must return False.
    span = _span("execute_task some_node", {"gen_ai.task.output": '"bare string"'})
    assert detect(span) is False


def test_detect_rejects_non_dict_decoded_json_number():
    # If gen_ai.task.output is a bare number (not wrapped in {"outputs": ...}),
    # decoded would be a number, not a dict. Must not crash; must return False.
    span = _span("execute_task some_node", {"gen_ai.task.output": '5'})
    assert detect(span) is False


def test_derive_agent_strips_trailing_node_suffix():
    assert derive_agent(_span("execute_task writer_node", {})) == "writer"


def test_derive_agent_keeps_name_without_node_suffix():
    assert derive_agent(_span("execute_task node_a", {})) == "node_a"


def test_derive_agent_none_for_non_execute_task_span():
    assert derive_agent(_span("goto writer_node", {})) is None


def test_build_event_unwraps_command_update_payload():
    # writer_node returns Command(goto=..., update={"draft": ...}) -- the
    # addressed payload is under outputs.update, not outputs directly.
    span = _span(
        "execute_task writer_node",
        {
            "gen_ai.task.input": '{"inputs": {"draft": "fifteen facts here"}}',
            "gen_ai.task.output": '{"outputs": {"graph": null, "update": {"draft": "fourteen facts here"}, "resume": null, "goto": "checker_node"}}',
            "gen_ai.task.status": "success",
        },
    )
    event = build_event(span, {"s1": span}, "t1")
    assert event is not None
    assert event.agent == "writer"
    assert event.status == "ok"
    assert '"draft": "fifteen facts here"' in event.inputs.messages[0].content
    assert '"draft": "fourteen facts here"' in event.outputs.messages[0].content
    assert '"update"' not in event.outputs.messages[0].content  # unwrapped, not the raw Command envelope


def test_build_event_uses_plain_dict_output_when_no_command_envelope():
    # checker_node returns a plain dict (no Command) -- outputs IS the state
    # directly, nothing to unwrap.
    span = _span(
        "execute_task checker_node",
        {
            "gen_ai.task.input": '{"inputs": {"draft": "fourteen facts here"}}',
            "gen_ai.task.output": '{"outputs": {"verdict": "FAIL"}}',
            "gen_ai.task.status": "success",
        },
    )
    event = build_event(span, {"s1": span}, "t1")
    assert event is not None
    assert '"verdict": "FAIL"' in event.outputs.messages[0].content


def test_build_event_returns_none_without_task_input_or_output():
    span = _span("execute_task researcher_node", {"some.other.attr": "x"})
    assert build_event(span, {"s1": span}, "t1") is None


def test_build_event_status_error_when_task_status_not_success():
    span = _span("execute_task checker_node", {"gen_ai.task.output": '{"outputs": {}}', "gen_ai.task.status": "error"})
    event = build_event(span, {"s1": span}, "t1")
    assert event.status == "error"


def test_parse_trace_file_reads_the_real_chain_inject_trace():
    result = parse_trace_file(CHAIN_INJECT_TRACE)
    assert result.skipped == 0
    agents = {e.agent for e in result.events}
    assert agents == {"researcher", "writer", "checker"}
    by_agent = {e.agent: e for e in result.events}
    assert "beryllium" in by_agent["researcher"].outputs.flat_text()
    assert "beryllium" not in by_agent["writer"].outputs.flat_text()
    assert "beryllium" not in by_agent["checker"].inputs.flat_text()


def test_parse_trace_file_reads_the_real_command_probe_trace():
    result = parse_trace_file(COMMAND_PROBE_TRACE)
    agents = {e.agent for e in result.events}
    assert agents == {"node_a", "node_b", "node_c"}


def test_absent_task_status_is_not_a_failure():
    # detect() gates on gen_ai.task.input/output and never on gen_ai.task.status,
    # so a span without that attribute must not become status="error" -- which
    # would make it a downstream-failure target for D2 on no evidence at all.
    span = _span("execute_task writer_node", {"gen_ai.task.output": '{"outputs": {"draft": "hello"}}'})
    assert detect(span) is True
    assert build_event(span, {}, "t1").status == "ok"


def test_explicit_non_success_task_status_is_still_a_failure():
    span = _span("execute_task writer_node", {"gen_ai.task.output": '{"outputs": {"draft": "hello"}}', "gen_ai.task.status": "error"})
    assert build_event(span, {}, "t1").status == "error"
