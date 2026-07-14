import json
from datetime import datetime, timedelta, timezone

from perpetrator.models import Event, EventKind, Payload, PayloadMessage
from perpetrator.extraction import extract_handoffs


def _event(event_id: str, agent: str, offset: int, input_text: str = "", output_text: str = "", output_is_json: bool = False) -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    return Event(
        id=event_id, trace_id="t1", parent_id=None, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(messages=[PayloadMessage(role="user", content=input_text)] if input_text else []),
        outputs=Payload(messages=[PayloadMessage(role="assistant", content=output_text, is_json=output_is_json)] if output_text else []),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_extract_handoffs_finds_structured_edge_and_ignores_shared_boilerplate():
    boilerplate = "COMMON SYSTEM PROMPT REPEATED IN EVERY CALL OF THIS RUN----X"  # >= 50 chars
    architect_output = json.dumps({"file_manifest": [{"path": "app.js", "exports": "startApp"}]})

    architect = _event("architect", "architect", 0, input_text=boilerplate + "brd", output_text=architect_output, output_is_json=True)
    gen_app = _event("gen-app", "file_generator", 5, input_text=boilerplate + "File to generate: app.js exports startApp")
    # a third, unrelated event carrying the SAME boilerplate so Suppression has >=3 events to flag it
    unrelated = _event("unrelated", "qa", 10, input_text=boilerplate + "totally different content")

    handoffs = extract_handoffs([architect, gen_app, unrelated], min_event_count=3)

    structured = [h for h in handoffs if h.mode == "structured" and h.from_event_id == "architect" and h.to_event_id == "gen-app"]
    assert len(structured) == 1
    assert "startApp" in structured[0].carried_content
