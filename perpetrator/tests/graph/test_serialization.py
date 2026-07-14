from datetime import datetime, timedelta, timezone
from pathlib import Path

from perpetrator.models import Event, EventKind, Payload
from perpetrator.graph.builder import build_graph, GRAPH_SCHEMA_VERSION


def _event(event_id: str, agent: str, offset: int, parent_id: str | None = None) -> Event:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=offset)
    return Event(
        id=event_id, trace_id="t1", parent_id=parent_id, agent=agent,
        kind=EventKind.LLM_CALL, t_start=start, t_end=start + timedelta(seconds=1),
        inputs=Payload(), outputs=Payload(),
        tokens_in=None, tokens_out=None, cost_usd=None, status="ok",
    )


def test_to_json_has_versioned_schema_and_round_trips_structure():
    a = _event("a", "architect", 0)
    b = _event("b", "file_generator", 5, parent_id="a")
    graph = build_graph([a, b], [])

    data = graph.to_json()

    assert data["schema_version"] == GRAPH_SCHEMA_VERSION
    assert {n["id"] for n in data["nodes"]} == {"a", "b"}
    assert len(data["edges"]) == 1
    edge = data["edges"][0]
    assert edge["from"] == "a" and edge["to"] == "b"
    assert edge["edge_type"] == "structural"
    assert edge["confidence"] == 1.0


def test_to_graphml_writes_a_file(tmp_path: Path):
    a = _event("a", "ba", 0)
    b = _event("b", "sa", 5, parent_id="a")
    graph = build_graph([a, b], [])

    out = tmp_path / "graph.graphml"
    graph.to_graphml(out)

    assert out.exists()
    assert out.read_text(encoding="utf-8").startswith("<?xml")
