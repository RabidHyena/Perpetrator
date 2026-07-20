# CLI (`perp analyze`, spec §4.7/§4.8) — acceptance gates

**Question:** can `perp analyze` be installed and run by someone who is not this project's author, correctly wraps the existing pipeline without distorting it, never leaks a secret, and stays offline by default? All five gates: yes.

## Gate 1: `perp analyze` matches a direct Reporter call, byte-for-byte

`perpetrator/tests/test_cli.py::test_perp_analyze_without_deep_matches_direct_reporter_call` and `::test_perp_analyze_with_deep_matches_direct_reporter_call` — both build the exact same pipeline independently (parse → `_combined_outcome_policy` → `langgraph_transfer_policy` → `extract_handoffs` → `build_graph` → detectors → `merge_hypotheses` → `render_terminal`) and assert the CLI's captured stdout is identical, not merely similar, to a direct call to `render_terminal`. Both pass. The CLI is a pure wrapper — it does not distort the report in either mode.

## Gate 2: offline invariant through the full CLI path + key discipline

- `test_perp_analyze_without_deep_makes_zero_network_calls`: `socket.socket`/`create_connection`/`getaddrinfo` are monkeypatched to raise, then `perp analyze` (no `--deep`) is invoked through the real `CliRunner` path (not the bare pipeline functions) — passes, confirming the default path never touches the network even when driven through the actual command.
- `test_env_key_value_never_appears_in_output_even_on_failure`: sets `NVIDIA_API_KEY` to a synthetic value, forces judge-client construction to fail, and asserts the key literal appears in neither stdout nor the exception — passes.
- `test_cli_source_never_defines_an_api_key_option`: reads `cli.py`'s actual source and asserts no `--api-key`-shaped option exists anywhere — the fourth secret-leak vector (a CLI flag, visible in process listings) is closed structurally, not by convention. Passes.
- `test_deep_flag_without_api_key_fails_cleanly`, confirmed against the real installed `perp` executable (not just `CliRunner`):
  ```
  Usage: perp analyze [OPTIONS] {trace}
  Try 'perp analyze --help' for help.
  +- Error ---------------------------------------------------------------------+
  | Invalid value: NVIDIA_API_KEY is not set in the environment; --deep cannot  |
  | run                                                                         |
  +-----------------------------------------------------------------------------+
  ```
  Clean CLI-style error, no raw traceback, no key involved (there is none set in this case).

## Gate 3 (the main gate): clean clone → vanilla venv → `pip install -e .` → `perp analyze` works

Full verbatim output: `research/week6/cli-pip-install-gate-output.txt`, produced by `research/week6/cli_pip_install_gate.sh`. Deliberately uses **none** of the project's own tooling:

```
== cloning /c/workspace/Perpetrator into .../clone (local clone, no GitHub dependency) ==
Cloning into '...\clone'...
done.
== creating a vanilla venv with the ambient system Python (not perpetrator/.venv) ==
ambient python: /c/Users/RabidHyena/AppData/Local/Microsoft/WindowsApps/python (Python 3.14.6)
== pip install -e . (plain pip, no uv) ==
Obtaining file:///.../clone/perpetrator
  ...
Collecting orjson>=3.10 (from perpetrator==0.1.0)
  Downloading orjson-3.11.9-cp314-cp314-win_amd64.whl.metadata (43 kB)
  ...
Successfully installed annotated-doc-0.0.4 annotated-types-0.7.0 colorama-0.4.6 markdown-it-py-4.2.0 mdurl-0.1.2 networkx-3.6.1 orjson-3.11.9 perpetrator-0.1.0 pydantic-2.13.4 pydantic-core-2.46.4 pygments-2.20.0 rich-15.0.0 shellingham-1.5.4 typer-0.27.0 typing-extensions-4.16.0 typing-inspection-0.4.2 xxhash-3.8.1
== perp analyze on the killer-demo trace ==
Corruption candidates (unranked set)
┌───────────────────────────────── [CANDIDATE] context_corruption ─────────────────────────────────┐
│ handoff: eqJFQeSBVN0= -> A7q1eZKnnSo=                                                            │
│ lost content: IV's optical path uses a beryllium prism                                           │
│ confidence: 0.82                                                                                 │
│ ⚠ --deep не запускался. Запусти --deep для причинного анализа.                                   │
└──────────────────────────────────────────────────────────────────────────────────────────────────┘

== cleanup ==
GATE 3: PASSED
```

The venv's Python (3.14.6, ambient/WindowsApps) is a genuinely different interpreter from `perpetrator/.venv`'s (3.12.13, `uv`-managed) — this is not the project's own tooling installing itself. `orjson` (a native-extension package, the one real wheel-availability risk named in the plan) resolved and installed a real `cp314` wheel with no build-from-source fallback needed. This is the "someone else can clone and run it" test the whole CLI step existed to pass.

## Gate 4: golden snapshot

```
223 passed, 1 skipped
```
(210 from the Week 6 Reporter baseline + 13 new CLI tests.)

```
capture_snapshot.py --check -> MATCH
```

`perp analyze` only calls existing pipeline functions (adapters, Extraction, Graph, Detectors, Merge, Reporter) — it does not modify any of them.

## Gate 5: `--output` receives the same (already redacted) text as stdout

`test_output_file_is_redacted_same_as_stdout` and `test_analyze_output_flag_writes_to_file_not_stdout` — the file written by `--output` is byte-identical to what would have gone to stdout, and nothing is printed to stdout when `--output` is used. Since `render_terminal`/`render_json` redact before returning text at all (Week 6's Reporter/redaction plans), there is no code path in `cli.py` that could write unredacted content to a file while stdout stays clean — both consume the exact same already-redacted string.

## Two real bugs found while making this actually run (not just pass `CliRunner` tests)

1. **Typer silently drops the subcommand name with a single registered command.** `typer`'s own `get_command()` (`typer/main.py`) collapses to a bare, no-subcommand-name CLI unless a `@app.callback()` is also registered — verified by reading the source, not guessed. Without it, `perp analyze trace.json` was parsed as `perp <trace="analyze">`, silently wrong. Fixed with an empty `@app.callback()`.
2. **The real installed `perp` executable crashed on a real Windows console.** `typer.echo()` writes through the actual console, and this environment's active codepage (cp1251) can't encode the Cyrillic caveat text or the `⚠` glyph (U+26A0). `CliRunner`'s in-memory buffer never exercises this path, so all 13 pytest tests passed while the real executable crashed — only caught by actually running `.venv/Scripts/perp.exe` directly. Fixed with `sys.stdout.reconfigure(encoding="utf-8")` in `main()`, the real process entry point.

Neither fix changed pipeline logic, report content, or test assertions — both are packaging/entry-point and console-encoding-boundary fixes, found by running the real artifact, not just its test suite.

## Addendum: `--deep` is no longer NVIDIA-only

Gate 2 above (and `cli-pip-install-gate-output.txt`) were captured when `_build_judge_client()` hardcoded `NvidiaJudgeClient` — accurate at the time, superseded since. `--deep` now supports `--judge-provider nvidia` (still the default) `| openai | anthropic | <custom> --judge-base-url ...`, dispatched through a generic `OpenAICompatJudgeClient` plus a separate `AnthropicJudgeClient`; the key-discipline proofs quoted above (env-only, no `--api-key` flag, structural source scan) still hold unchanged for every provider. Full gates for the provider work: `research/week6/judge-provider-gate.md`. This file's Gate 2 transcript is left as originally captured (historical record, not rewritten), same convention as `reporter-gate.md`'s own addendum after its i18n fix.

## Documented, current scope boundaries (repeated from the plan, so a future reader hitting one finds the explanation here)

- **Outcome recognition**: `perp analyze` recognizes exactly the two conventions this project has built (`noob_outcome_policy`, `chain_inject_outcome_policy`), tried in that order via a first-match-wins combinator safe because the two gate on mutually exclusive `event.agent` values. A third framework's trace parses and runs D1 correctly; D2 finds no downstream failures until a matching outcome policy exists for it.
- **`--deep`'s failure description**: derived generically from D2's own status/outcome Evidence on the failure event (`context_corruption.py`) — thinner than a bespoke checker's free-text explanation, but the only thing generically available on any trace.
- **`--deep`'s failure-grouping**: supports exactly one shared downstream failure per run (grouped by `chain[-1]`). More than one distinct failure among `corruption_candidates` raises a clear error rather than guessing how to merge multiple `JudgeVerdict`s — untested territory, not silently handled.
- **`--config`, verbosity flags**: deliberately not built. Add only against a real, named need.
