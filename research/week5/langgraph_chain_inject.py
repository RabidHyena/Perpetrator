"""§1.8 follow-up: a LangGraph chain written with ADDRESSED handoff
(`Command(goto=..., update=...)`) carrying a payload, with a LABELED injection
(§6) that cuts fact F4 from the writer->checker addressed transfer.

WHY NO LLM. The binary questions here are structural -- does the addressed
handoff-with-loss appear in the trace, and does Perpetrator read it -- and a
deterministic stand answers them with an EXACT ground truth (we cut F4;
preserved() confirms F4 gone and the other 14 intact) at zero spend and no key.
§1.6 already measured that nemotron preserves all 15 facts (0/10 loss), so an
LLM writer would add cost and paraphrase noise without changing the structural
answer. The injection is what creates the loss, and it is deterministic.

WHERE THE CUT GOES, and why there. extract_handoffs compares A.output against
B.input: a loss is only visible as a HANDOFF loss if content falls in the
TRANSFER (A holds X, B receives Y<X), not inside a node. So the writer holds
all 15 (its input from the researcher) and ADDRESSES only 14 to the checker via
Command(goto="checker_node", update={draft: cut}). That mirrors NoOB's
FAULT_INJECT exactly (sa produced the full spec; the truncated one was written
to state) -- but here the transfer is an ADDRESSED, traceable event, which on
NoOB/CrewAI it was not (§1.8).

§1.5 asymmetry preserved: the checker holds its 15-fact reference from its OWN
node definition (REFERENCE below), never from upstream state, so it can notice
F4 missing from the addressed draft.

Run (NoOB venv has langgraph 1.0.10 + langchain-instrumentation 0.62.1; no key):
    "/c/workspace/Project NoOB/.venv/Scripts/python.exe" research/week5/langgraph_chain_inject.py
"""
from __future__ import annotations

import json
import sys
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

sys.path.insert(0, str(Path(__file__).parent))
from facts import FACTS, preserved  # noqa: E402

OUT = Path(__file__).parent / "langgraph_chain_inject_trace.json"
INJECT_FACT_ID = "F4"  # "beryllium prism" -- contentful, single distinctive anchor
_FACT_BY_ID = {f["id"]: f for f in FACTS}
_FULL_DRAFT = "\n".join(f"- {f['text']}" for f in FACTS)
# The checker's reference lives HERE, in the node definition -- spec 1.5, never
# from upstream state.
REFERENCE = [f["text"] for f in FACTS]


def drop_fact(draft: str, fact_id: str) -> str:
    """Deterministically remove the line stating fact_id. The stand builds the
    draft one fact per line, so this is an exact, single-fact cut -- no LLM, no
    ambiguity. Verified by the asserts in writer_node, not by trust."""
    target = _FACT_BY_ID[fact_id]["text"]
    return "\n".join(line for line in draft.splitlines() if line.strip() != f"- {target}")


class State(TypedDict):
    draft: str
    verdict: str


def researcher_node(state: State) -> Command[Literal["writer_node"]]:
    # Produces the full 15-fact draft and ADDRESSES it to the writer.
    return Command(goto="writer_node", update={"draft": _FULL_DRAFT})


def writer_node(state: State) -> Command[Literal["checker_node"]]:
    held = state["draft"]  # what the writer received: all 15
    assert preserved(held)[INJECT_FACT_ID] is True, "writer must hold F4 before the cut"
    forwarded = drop_fact(held, INJECT_FACT_ID)  # LABELED injection (spec 6): cut F4 from the addressed transfer
    got = preserved(forwarded)
    assert got[INJECT_FACT_ID] is False, "injection must remove F4"
    assert all(got[fid] for fid in got if fid != INJECT_FACT_ID), "injection must remove ONLY F4"
    # The writer HOLDS 15 but ADDRESSES only 14 to the checker: the loss is in
    # the transfer, which is exactly what makes it a handoff loss (not an
    # inside-node drop).
    return Command(goto="checker_node", update={"draft": forwarded})


def checker_node(state: State) -> dict:
    received = preserved(state["draft"])
    missing = [fid for fid in received if not received[fid]]
    verdict = "FAIL" if missing else "PASS"
    return {"verdict": f"{verdict} missing={missing}"}


def build_graph():
    builder = StateGraph(State)
    builder.add_node("researcher_node", researcher_node)
    builder.add_node("writer_node", writer_node)
    builder.add_node("checker_node", checker_node)
    builder.add_edge(START, "researcher_node")
    return builder.compile()


class FileOTLPExporter(SpanExporter):
    def __init__(self, path: Path):
        self.path = path
        self.path.write_text("", encoding="utf-8")

    def export(self, spans) -> SpanExportResult:
        obj = json.loads(MessageToJson(encode_spans(spans)))
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass


def main() -> None:
    provider = TracerProvider(resource=Resource.create({"service.name": "langgraph-chain-inject"}))
    provider.add_span_processor(SimpleSpanProcessor(FileOTLPExporter(OUT)))
    trace.set_tracer_provider(provider)
    LangchainInstrumentor().instrument()

    result = build_graph().invoke({"draft": "", "verdict": ""})

    provider.shutdown()
    print("injected fact:", INJECT_FACT_ID, "=", _FACT_BY_ID[INJECT_FACT_ID]["text"])
    print("checker verdict:", result["verdict"])
    print(f"trace written -> {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
