#!/usr/bin/env bash
# Captures exactly one canary trace by reusing the SAME OTel Collector NoOB's
# capture_run.sh uses (same docker-compose service, same file-write path) --
# no new collector config. Same discipline: restart, healthcheck-adjacent
# wait, run, stabilize, copy.
set -uo pipefail

NOOB_ROOT="/c/workspace/Project NoOB"
TRACE_FILE="$NOOB_ROOT/output/traces/noob-traces.json"
DEST="/c/workspace/Perpetrator/research/week3/canary/foreign_trace.json"

cd "$NOOB_ROOT"
echo "== restart collector, clear trace file =="
mkdir -p output/traces
rm -f "$TRACE_FILE"
docker compose restart otel-collector
sleep 3

cd "/c/workspace/Perpetrator/research/week3/canary"
echo "== running crew_app.py (2 real LLM calls) =="
# CrewAI's own internal Telemetry singleton claims the global OTel
# TracerProvider slot at import time (pointing at CrewAI's own SaaS
# endpoint), which silently blocks crew_app.py's own OTLP-to-localhost
# provider from ever being installed -- the trace file stays empty even
# though the crew runs successfully. Disabling it is required for our
# collector to receive anything.
export CREWAI_DISABLE_TELEMETRY=true
uv run python crew_app.py

echo "== waiting for trace file to stabilize =="
prev_size=-1
stable=0
for _ in $(seq 1 30); do
  size=$(wc -c < "$TRACE_FILE" 2>/dev/null || echo 0)
  if [ "$size" = "$prev_size" ] && [ "$size" != "0" ]; then
    stable=$((stable + 1))
    [ "$stable" -ge 3 ] && break
  else
    stable=0
  fi
  prev_size=$size
  sleep 1
done
if [ ! -s "$TRACE_FILE" ]; then
  echo "ABORT: $TRACE_FILE empty/missing after run." >&2
  exit 1
fi

echo "== redacting known secret env-var values from the raw trace (in-process, value never logged/echoed) =="
# Defense-in-depth alongside the shape-based gate below: opentelemetry-instrumentation-crewai
# dumps the full LLM object (including api_key) into span attributes unconditionally --
# no application-level config avoids this (see README.md). If we know the literal secret
# value that was in scope for this run (sourced from .env), scrub it from the raw trace
# text directly, in-process -- never as a CLI arg (which could appear in a process
# listing), never echoed.
NVIDIA_API_KEY="$NVIDIA_API_KEY" TRACE_FILE_PATH="$TRACE_FILE" uv run python -c "
import os
from pathlib import Path

path = Path(os.environ['TRACE_FILE_PATH'])
key = os.environ.get('NVIDIA_API_KEY', '')
if not key:
    print('NVIDIA_API_KEY not set -- skipping known-value redaction (shape-based gate below still applies)')
else:
    text = path.read_text(encoding='utf-8')
    count = text.count(key)
    if count:
        path.write_text(text.replace(key, '[REDACTED]'), encoding='utf-8')
        print(f'redacted {count} occurrence(s) of the known API key from the raw trace')
    else:
        print('known API key value not found verbatim in the raw trace (nothing to redact)')
"

echo "== scanning for secret-shaped strings before copy (mandatory gate) =="
# opentelemetry-instrumentation-crewai==0.62.1's _extract_attributes() dumps
# str(obj.__dict__) unconditionally for LLM/Agent-kind spans -- this has
# already leaked a real NVIDIA API key into a captured trace once (Week 3
# incident: the key ends up in crewai.agent.agent_executor/crewai.agent.llm
# attributes regardless of how the LLM object was constructed -- verified
# no application-level config avoids it, see research/week3/canary/README.md).
# This is not optional and must not be bypassed.
SECRET_PATTERN='api[_-]?key[^A-Za-z0-9]{1,3}[A-Za-z0-9_-]{16,}|nvapi-[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9_-]{16,}|Bearer[[:space:]]+[A-Za-z0-9._-]{16,}'
if grep -Eiq "$SECRET_PATTERN" "$TRACE_FILE"; then
  echo "ABORT: secret-shaped string found in $TRACE_FILE (api_key=/nvapi-/sk-/Bearer pattern) -- refusing to copy or commit. Rotate any exposed key, redact the source, and re-run. Do not bypass this check." >&2
  exit 1
fi
echo "no secret-shaped strings found -- proceeding to copy"

cp "$TRACE_FILE" "$DEST"
echo "Copied canary trace to $DEST ($(wc -c < "$DEST") bytes)"
