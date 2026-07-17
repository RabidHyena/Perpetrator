"""§1.8 decisive probe: does LangGraph's first-class addressed handoff --
`Command(goto="B", update={...})` -- appear in the OTLP trace as an ADDRESSED
transfer event/attribute, distinguishable from fan-out / shared-state writes?

This is a MEASUREMENT STAND, not a demo. It is built to answer a binary
question honestly, and any answer is equally valuable:

  - EMITS  -> §1.8 narrows: star constructions give no signal, addressed ones
             do; D2's domain is non-empty on such frameworks; a killer-demo
             becomes possible there.
  - DOES NOT EMIT -> §1.8 hardens toward an ecosystem conclusion: even
             first-class-handoff frameworks pass control without a traceable
             addressed transfer, and D2 stays "code ready, ecosystem produces
             no input".

DELIBERATELY minimal and NOT tuned toward either outcome: three plain nodes,
each handing control to the next via an explicit `Command(goto=..., update=...)`
-- a real addressed transition, not a shared-state broadcast. No LLM (routing
is pure Pregel), so zero spend and no API key is touched.

Same instrumentation that produced Corpus v1, verbatim: langgraph 1.0.10 +
opentelemetry-instrumentation-langchain 0.62.1 (`LangchainInstrumentor`). The
ONLY thing swapped from NoOB's tracing.py is the exporter: NoOB ships spans to
an OTLP collector (Docker); here a file exporter writes the SAME OTLP/JSON
shape the collector writes (protojson of ExportTraceServiceRequest, one object
per line), so the schema_v1 parse question is apples-to-apples and no collector
is needed.

Run (NoOB venv has the stack; no .env, no key needed):
    "/c/workspace/Project NoOB/.venv/Scripts/python.exe" research/week5/langgraph_command_probe.py
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from google.protobuf.json_format import MessageToJson
from langgraph.graph import START, StateGraph
from langgraph.types import Command
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.instrumentation.langchain import LangchainInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from typing_extensions import TypedDict

OUT = Path(__file__).parent / "langgraph_command_trace.json"


class FileOTLPExporter(SpanExporter):
    """Writes spans in the same OTLP/JSON shape a collector's file exporter
    produces: protojson of ExportTraceServiceRequest, one compact object per
    line (JSONL), matching research/week3/canary/foreign_trace.json's shape."""

    def __init__(self, path: Path):
        self.path = path
        self.path.write_text("", encoding="utf-8")

    def export(self, spans) -> SpanExportResult:
        request = encode_spans(spans)
        obj = json.loads(MessageToJson(request))  # camelCase, like the collector
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass


class State(TypedDict):
    payload: str
    trail: list[str]


# Each node hands control to a NAMED next node and ships a payload with it --
# LangGraph's first-class addressed handoff. The payload carries a distinctive
# marker so we can tell, in the trace, whether the TRANSFERRED content is
# visible on the transition (what D2 would analyze for loss).
def node_a(state: State) -> Command[Literal["node_b"]]:
    return Command(goto="node_b", update={"payload": "HANDOFF_A_TO_B::addressed-content-alpha", "trail": ["A"]})


def node_b(state: State) -> Command[Literal["node_c"]]:
    return Command(goto="node_c", update={"payload": "HANDOFF_B_TO_C::addressed-content-beta", "trail": state["trail"] + ["B"]})


def node_c(state: State) -> dict:
    return {"trail": state["trail"] + ["C"]}


def build_graph():
    builder = StateGraph(State)
    builder.add_node("node_a", node_a)
    builder.add_node("node_b", node_b)
    builder.add_node("node_c", node_c)
    builder.add_edge(START, "node_a")
    # No add_edge for A->B or B->C: control transfer is expressed ONLY through
    # Command(goto=...), i.e. the addressed handoff under test.
    return builder.compile()


def main() -> None:
    provider = TracerProvider(resource=Resource.create({"service.name": "langgraph-command-probe"}))
    provider.add_span_processor(SimpleSpanProcessor(FileOTLPExporter(OUT)))
    trace.set_tracer_provider(provider)
    LangchainInstrumentor().instrument()

    graph = build_graph()
    result = graph.invoke({"payload": "INITIAL", "trail": []})

    provider.shutdown()
    print("graph result:", result)
    print(f"trace written -> {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
