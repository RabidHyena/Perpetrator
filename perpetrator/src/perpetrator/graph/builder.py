from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx

from perpetrator.models import Event, Handoff

STRUCTURAL_CONFIDENCE = 1.0
TEMPORAL_CONFIDENCE = 0.2
GRAPH_SCHEMA_VERSION = 1


@dataclass
class CausalGraph:
    graph: nx.DiGraph
    events_by_id: dict[str, Event] = field(default_factory=dict)

    def to_json(self) -> dict:
        """Versioned JSON schema (spec 3.1, 4.4) -- nodes carry the full
        Event as its own pydantic JSON shape, edges carry type/confidence
        (the Handoff object itself is not duplicated here -- callers needing
        it use events_by_id plus the from/to ids to look up Extraction's
        original output)."""
        nodes = [
            {"id": node_id, "event": self.graph.nodes[node_id]["event"].model_dump(mode="json")}
            for node_id in self.graph.nodes
        ]
        edges = [
            {
                "from": u,
                "to": v,
                "edge_type": data["edge_type"],
                "confidence": data["confidence"],
            }
            for u, v, data in self.graph.edges(data=True)
        ]
        return {"schema_version": GRAPH_SCHEMA_VERSION, "nodes": nodes, "edges": edges}

    def to_graphml(self, path: Path) -> None:
        """GraphML export (spec 4.4) -- networkx can't serialize arbitrary
        objects as attributes, so node/edge attrs are reduced to primitives
        first (a copy, the original graph is untouched)."""
        export = nx.DiGraph()
        for node_id, data in self.graph.nodes(data=True):
            event = data["event"]
            export.add_node(node_id, agent=event.agent or "", kind=str(event.kind), status=event.status)
        for u, v, data in self.graph.edges(data=True):
            export.add_edge(u, v, edge_type=data["edge_type"], confidence=data["confidence"])
        nx.write_graphml(export, path)


def build_graph(events: list[Event], handoffs: list[Handoff]) -> CausalGraph:
    """list[Event] + list[Handoff] -> DiGraph (spec 4.4). Edge priority is
    structural, then data_flow, then temporal as fallback: a temporal edge
    is added for every chronologically-adjacent (prev, cur) pair in the same
    trace UNLESS that specific pair already has an edge -- checked per-pair,
    not by cur's overall in-degree (a real bug found during Week 4 design:
    an unrelated data_flow edge landing on cur first would otherwise skip
    connecting it to its true chronological predecessor, fragmenting the
    backbone -- see plan's "Point 4" section)."""
    g = nx.DiGraph()
    events_by_id = {e.id: e for e in events}
    for e in events:
        g.add_node(e.id, event=e)

    # structural: parent_id -> id
    for e in events:
        if e.parent_id is not None and e.parent_id in events_by_id:
            g.add_edge(e.parent_id, e.id, edge_type="structural", confidence=STRUCTURAL_CONFIDENCE, handoff=None)

    # data_flow: from Extraction's handoffs
    for h in handoffs:
        if h.from_event_id in events_by_id and h.to_event_id in events_by_id:
            if g.has_edge(h.from_event_id, h.to_event_id):
                # Higher-priority edge already exists (e.g. structural) -- don't
                # overwrite its edge_type/confidence, but don't silently drop the
                # Handoff either: attach it so detectors reading handoff/loss_report
                # off graph edges don't go blind on this pair.
                g[h.from_event_id][h.to_event_id]["handoff"] = h
            else:
                g.add_edge(h.from_event_id, h.to_event_id, edge_type="data_flow", confidence=h.confidence, handoff=h)

    # temporal fallback: per-pair, not per-node in-degree
    by_trace: dict[str, list[Event]] = {}
    for e in events:
        by_trace.setdefault(e.trace_id, []).append(e)
    for trace_events in by_trace.values():
        ordered = sorted(trace_events, key=lambda e: e.t_start)
        for prev, cur in zip(ordered, ordered[1:]):
            if not g.has_edge(prev.id, cur.id):
                g.add_edge(prev.id, cur.id, edge_type="temporal", confidence=TEMPORAL_CONFIDENCE, handoff=None)

    return CausalGraph(graph=g, events_by_id=events_by_id)


def path_confidence(graph: CausalGraph, path: list[str]) -> float | None:
    """min-over-edges (spec 3.4) for an existing graph path -- EXCEPT a path
    consisting ENTIRELY of temporal edges asserts no causal claim at all
    (spec 3.3: temporal edges 'never form a chain by themselves') and
    returns None, not a number. A MIXED path (some temporal, some not) is a
    real, if weak, claim: the temporal hop's low confidence becomes the
    bottleneck via min(), which is spec 3.4's own mechanism for surfacing
    the weakest link -- not a special case. Both LoopDetector (D1) and
    ContextCorruptionDetector (D2) use this single implementation so the
    rule is enforced in exactly one place."""
    if len(path) < 2:
        return None
    edge_types: list[str] = []
    confidences: list[float] = []
    for u, v in zip(path, path[1:]):
        edge = graph.graph.get_edge_data(u, v)
        if edge is None:
            return None
        edge_types.append(edge["edge_type"])
        confidences.append(edge["confidence"])
    if all(t == "temporal" for t in edge_types):
        return None
    return min(confidences)
