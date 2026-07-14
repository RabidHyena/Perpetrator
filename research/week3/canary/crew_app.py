"""Standalone CrewAI script — Perpetrator Week 3's non-NoOB validation canary.
Two agents, two tasks with an EXPLICIT context dependency (CrewAI's own
handoff mechanism) so there is one known-real handoff to check for in Task 9.
Reads NVIDIA_API_KEY from the environment (source NoOB's .env before running:
`set -a && source "/c/workspace/Project NoOB/.env" && set +a` — never copy
the key into a file in this directory).
"""
from __future__ import annotations

import os

from crewai import LLM, Agent, Crew, Process, Task
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.crewai import CrewAIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


def configure_tracing() -> None:
    provider = TracerProvider(resource=Resource.create({"service.name": "canary-crewai"}))
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint="http://localhost:4318/v1/traces"))
    )
    trace.set_tracer_provider(provider)
    CrewAIInstrumentor().instrument()


def shutdown_tracing() -> None:
    trace.get_tracer_provider().shutdown()


def main() -> None:
    os.environ.setdefault("TRACELOOP_TRACE_CONTENT", "true")
    configure_tracing()

    llm = LLM(
        model="openai/nvidia/llama-3.3-nemotron-super-49b-v1.5",
        base_url="https://integrate.api.nvidia.com/v1",
        api_key=os.environ["NVIDIA_API_KEY"],
        temperature=0.2,
        max_tokens=2048,
    )

    researcher = Agent(
        role="Researcher",
        goal="Produce a short bullet-point list of facts about the given topic",
        backstory="A researcher who writes terse, factual bullet points.",
        llm=llm,
    )
    writer = Agent(
        role="Writer",
        goal="Turn bullet points into a short prose paragraph",
        backstory="A writer who turns bullet points into flowing prose, preserving every fact.",
        llm=llm,
    )

    research_task = Task(
        description="List 3 short bullet-point facts about the topic: {topic}",
        expected_output="3 bullet points, each one short factual sentence.",
        agent=researcher,
    )
    writing_task = Task(
        description="Write a single short paragraph (2-3 sentences) that includes every fact from the research.",
        expected_output="A short prose paragraph covering all the researched facts.",
        agent=writer,
        context=[research_task],
    )

    crew = Crew(
        agents=[researcher, writer],
        tasks=[research_task, writing_task],
        process=Process.sequential,
        verbose=True,
    )
    result = crew.kickoff(inputs={"topic": "the history of the compass"})
    print(result)

    shutdown_tracing()


if __name__ == "__main__":
    main()
