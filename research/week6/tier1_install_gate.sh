#!/usr/bin/env bash
# Tier 1 / gate 1a: the README's quickstart must work VERBATIM, and a
# provider whose SDK is genuinely optional must fail with a CLI error
# rather than a ModuleNotFoundError traceback.
#
# Same discipline as cli_pip_install_gate.sh: clean clone, ambient Python,
# plain pip, none of the project's own tooling. Additionally applies the
# uncommitted working-tree diff into the clone, so this can be run as
# pre-commit evidence rather than only after the fact.
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK_DIR="$(mktemp -d)"
TRACE_REL="research/week5/langgraph_chain_inject_live_trace.json"
FAILED=0

echo "== cloning $REPO_ROOT (local clone, no GitHub dependency) =="
git clone --quiet "$REPO_ROOT" "$WORK_DIR/clone"

if ! git -C "$REPO_ROOT" diff --quiet HEAD; then
  echo "== applying uncommitted working-tree diff into the clone (pre-commit run) =="
  git -C "$REPO_ROOT" diff HEAD > "$WORK_DIR/wt.patch"
  git -C "$WORK_DIR/clone" apply "$WORK_DIR/wt.patch"
fi

echo "== vanilla venv with the ambient system Python (not perpetrator/.venv) =="
AMBIENT_PYTHON="$(command -v python)"
echo "ambient python: $AMBIENT_PYTHON ($("$AMBIENT_PYTHON" --version 2>&1))"
"$AMBIENT_PYTHON" -m venv "$WORK_DIR/venv"
PY="$WORK_DIR/venv/Scripts/python.exe"
PERP="$WORK_DIR/venv/Scripts/perp.exe"

echo "== pip install -e .  <- EXACTLY what the README says, no extras =="
"$PY" -m pip install --quiet -e "$WORK_DIR/clone/perpetrator" 2>&1 | tail -3
echo "installed openai? -> $("$PY" -c "import openai; print('yes', openai.__version__)" 2>&1 | tail -1)"
echo "installed anthropic? -> $("$PY" -c "import anthropic" 2>&1 | tail -1)"

# Keys must be absent: this gate proves the failure SHAPE, never makes a call.
unset NVIDIA_API_KEY OPENAI_API_KEY ANTHROPIC_API_KEY

check() {
  local label="$1"; shift
  echo
  echo "== $label =="
  local out
  out="$("$@" 2>&1)"
  echo "$out"
  if grep -q "Traceback (most recent call last)" <<<"$out"; then
    echo "!! FAIL: raw traceback reached the user"
    FAILED=1
  fi
  if grep -q "ModuleNotFoundError" <<<"$out"; then
    echo "!! FAIL: ModuleNotFoundError surfaced"
    FAILED=1
  fi
}

check "perp analyze (default path)" \
  "$PERP" analyze "$WORK_DIR/clone/$TRACE_REL"

check "perp analyze --deep, no key set (must reach the KEY check, i.e. openai imported fine)" \
  "$PERP" analyze "$WORK_DIR/clone/$TRACE_REL" --deep

check "perp analyze --deep --judge-provider anthropic (extra NOT installed)" \
  "$PERP" analyze "$WORK_DIR/clone/$TRACE_REL" --deep --judge-provider anthropic --judge-model some-model

echo
echo "== cleanup =="
rm -rf "$WORK_DIR"
if [ "$FAILED" -eq 0 ]; then echo "TIER 1 GATE 1a: PASSED"; else echo "TIER 1 GATE 1a: FAILED"; exit 1; fi
