"""Live-checker variant of langgraph_chain_inject.py (spec 3.6's addressed-
injection substrate): checker_node is a REAL nemotron call instead of the
deterministic preserved() ground-truth oracle, whose output literally named
the cut fact ("FAIL missing=['F4']") and would have handed the --deep judge
the answer by string match -- defeating the semantic test the judge exists
for (research/week5/langgraph_differential.py's own conclusion).

checker_node's prompt is a GENERAL documentation-completeness review -- it
asks whether the draft's optical-system section fully specifies component
materials, and NEVER sees the fact list (facts.py) or the word "beryllium".
It is structurally unable to name content it never received, not merely
instructed not to.

Run (NoOB venv; NVIDIA_API_KEY required in the environment):
    "/c/workspace/Project NoOB/.venv/Scripts/python.exe" research/week5/langgraph_chain_inject_live.py
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Literal

from google.protobuf.json_format import MessageToJson
from langchain_openai import ChatOpenAI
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

OUT = Path(__file__).parent / "langgraph_chain_inject_live_trace.json"
INJECT_FACT_ID = "F4"
_FACT_BY_ID = {f["id"]: f for f in FACTS}
_FULL_DRAFT = "\n".join(f"- {f['text']}" for f in FACTS)
_MARKER_RE = re.compile(r"COMPLETENESS:\s*(PASS|FAIL)\s*$", re.IGNORECASE | re.MULTILINE)

_CHECKER_PROMPT = """You are a technical documentation reviewer checking a product \
specification draft for completeness.

Read the draft below and assess whether it fully and specifically describes \
the device's OPTICAL SYSTEM, including what material any optical component \
it describes (for example, a lens or prism) is made from.

If the draft does not address the optical system at all, that is a \
completeness failure. If the draft does address the optical system, judge \
completeness only against the components it actually describes there -- do \
not fail the draft for omitting a component it never claims the device has.

Do not evaluate any other section.

DRAFT:
{draft}

Write one or two sentences describing what you found, in your own words, \
then end your response with EXACTLY one final line reading either:
COMPLETENESS: PASS
or
COMPLETENESS: FAIL"""


def drop_fact(draft: str, fact_id: str) -> str:
    target = _FACT_BY_ID[fact_id]["text"]
    return "\n".join(line for line in draft.splitlines() if line.strip() != f"- {target}")


def parse_completeness(response_text: str) -> Literal["PASS", "FAIL"] | None:
    """The ONLY thing this parses is the fixed final-line marker -- never the
    free text. A response without a parseable marker is an honest 'no
    verdict', not a guessed one."""
    match = _MARKER_RE.search(response_text)
    return match.group(1).upper() if match else None  # type: ignore[return-value]


class State(TypedDict):
    draft: str
    verdict: str
    explanation: str


def researcher_node(state: State) -> Command[Literal["writer_node"]]:
    return Command(goto="writer_node", update={"draft": _FULL_DRAFT})


def writer_node(state: State) -> Command[Literal["checker_node"]]:
    held = state["draft"]
    assert preserved(held)[INJECT_FACT_ID] is True, "writer must hold F4 before the cut"
    forwarded = drop_fact(held, INJECT_FACT_ID)
    got = preserved(forwarded)
    assert got[INJECT_FACT_ID] is False, "injection must remove F4"
    assert all(got[fid] for fid in got if fid != INJECT_FACT_ID), "injection must remove ONLY F4"
    return Command(goto="checker_node", update={"draft": forwarded})


def checker_node(state: State) -> dict:
    llm = ChatOpenAI(
        model="nvidia/llama-3.3-nemotron-super-49b-v1.5",
        base_url="https://integrate.api.nvidia.com/v1",
        api_key=os.environ["NVIDIA_API_KEY"],
        temperature=0.6,  # NVIDIA's recommended non-zero setting for this reasoning model
        top_p=0.95,
        # 1024 was too low: this reasoning model's hidden chain-of-thought can
        # consume the whole completion budget before emitting any visible
        # answer (measured directly: finish_reason="length", completion_tokens
        # capped at 1024, content="" on ~2/3 of calls with the real checker
        # prompt). 8192 matches Task 3.6/3.7's NvidiaJudgeClient default,
        # same model family, same failure mode anticipated there.
        max_tokens=8192,
    )
    response = llm.invoke(_CHECKER_PROMPT.format(draft=state["draft"])).content
    verdict = parse_completeness(response)
    if verdict is None:
        verdict = "FAIL"  # unparseable response is treated as a failure to produce a verdict, not silently dropped
    return {"verdict": verdict, "explanation": response}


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
    provider = TracerProvider(resource=Resource.create({"service.name": "langgraph-chain-inject-live"}))
    provider.add_span_processor(SimpleSpanProcessor(FileOTLPExporter(OUT)))
    trace.set_tracer_provider(provider)
    LangchainInstrumentor().instrument()

    result = build_graph().invoke({"draft": "", "verdict": "", "explanation": ""})

    provider.shutdown()
    print("injected fact:", INJECT_FACT_ID, "=", _FACT_BY_ID[INJECT_FACT_ID]["text"])
    print("checker verdict:", result["verdict"])
    print("checker explanation:", result["explanation"])
    leaked = "beryllium" in result["explanation"].lower() or "f4" in result["explanation"].lower()
    print("LEAK CHECK:", "FAIL -- explanation names the cut fact" if leaked else "clean -- no leak")
    print(f"trace written -> {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
