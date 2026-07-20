#!/usr/bin/env bash
# Gate 3: someone who is NOT this project's author, with no `uv`, clones
# the repo and runs `pip install -e .`. Deliberately does NOT use
# perpetrator/.venv or `uv` anywhere below -- that would defeat the point.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK_DIR="$(mktemp -d)"
echo "== cloning $REPO_ROOT into $WORK_DIR/clone (local clone, no GitHub dependency) =="
git clone "$REPO_ROOT" "$WORK_DIR/clone"

echo "== creating a vanilla venv with the ambient system Python (not perpetrator/.venv) =="
AMBIENT_PYTHON="$(command -v python)"
echo "ambient python: $AMBIENT_PYTHON ($("$AMBIENT_PYTHON" --version))"
"$AMBIENT_PYTHON" -m venv "$WORK_DIR/venv"

echo "== pip install -e . (plain pip, no uv) =="
"$WORK_DIR/venv/Scripts/python.exe" -m pip install -e "$WORK_DIR/clone/perpetrator"

echo "== perp analyze on the killer-demo trace =="
"$WORK_DIR/venv/Scripts/perp.exe" analyze "$WORK_DIR/clone/research/week5/langgraph_chain_inject_live_trace.json"

echo "== cleanup =="
rm -rf "$WORK_DIR"
echo "GATE 3: PASSED"
