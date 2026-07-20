# Provider-agnostic `--deep` — acceptance gates

**Motivation:** an audit of the `--deep` judge's NVIDIA coupling (prompted directly, code read verbatim) found the architecture was already correct — `JudgeClient` is a `Protocol` (`complete(prompt) -> str`), `judge.py`'s prompt/parsing/caching are provider-agnostic, and NVIDIA-specific code was confined to exactly two places: `nvidia.py` and `cli.py`'s `_build_judge_client`. The choice was never surfaced to a user, though — a tool that only works with one named vendor's paid API is not honest to a reader without an NVIDIA key. This plan exposes the choice without touching the validated core.

## Gate 1: killer-demo on the nvidia default is byte-identical (no regression)

The refactor turns `NvidiaJudgeClient` into a subclass of the new `OpenAICompatJudgeClient`. Direct proof this changed nothing observable: `perp analyze --deep` (nvidia is the default provider, no flags needed) against the killer-demo trace, using the same recorded verdict fixture (`research/week5/fixtures/chain_inject_verdict.json`) that produced `research/week6/reporter-killer-demo-output.txt`'s `WITH --deep` block, compared byte-for-byte against that frozen file:

```
MATCH
```

(Full comparison script output — `actual == expected_block` after `.rstrip("\n")` on both sides, no diff printed because there was none.) This is checked directly against the frozen artifact from the Reporter/CLI plans, not re-derived and compared to itself — a re-derivation would be tautological; this is not.

This is also covered on every future run by `test_perp_analyze_with_deep_matches_direct_reporter_call` (`perpetrator/tests/test_cli.py`), which recomputes the expected `render_terminal` output from the same fixture and compares to `perp analyze --deep`'s real stdout.

## Gate 2: offline invariant holds regardless of `--judge-provider`

`--judge-provider` is parsed unconditionally; a client must never be constructed unless `--deep` is actually passed, no matter which provider was named:

```python
def test_perp_analyze_without_deep_makes_zero_network_calls_regardless_of_provider_flag(no_network):
    result = runner.invoke(app, ["analyze", str(TRACE), "--judge-provider", "openai"])
    assert result.exit_code == 0
    assert "beryllium prism" in result.output
```

`tests/deep/test_offline_by_default.py::test_the_judge_never_leaks_into_the_default_path` was extended to import all four judge-adjacent modules (`judge`, `nvidia`, `openai_compat`, `anthropic`) under the same no-network fixture — none of their SDK imports (`openai`, `anthropic`) happen at module import time, only lazily inside each client's `__init__`.

## Gate 3: generic-provider path proven structurally, not live

```python
def test_judge_provider_openai_dispatches_to_openai_compat_client(monkeypatch):
    ...
    monkeypatch.setattr("perpetrator.deep.openai_compat.OpenAICompatJudgeClient", _FakeOpenAICompat)
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep", "--judge-provider", "openai"])
    assert result.exit_code == 0
    assert calls["api_key_env"] == "OPENAI_API_KEY"
```

**Explicitly not done: a live run against a real second provider.** No OpenAI or Anthropic key was available in this environment. This gate proves the dispatch and request shape are structurally correct via a mocked client — the same technique this project used for the nvidia path before its own differential gate existed — but it is not equivalent to a live differential test. Treat it as: the plumbing is correct; the judgment quality of any non-nvidia provider is an open question, not a validated one (see the Honesty section below).

Two more structural gates on the same dispatcher: `test_judge_custom_provider_requires_base_url_and_key_env` (an unknown provider name with no `--judge-base-url` fails cleanly, naming the missing flag) and `test_judge_anthropic_provider_requires_explicit_model` (no invented default model for the one provider this project hasn't validated at all).

## Gate 4: golden snapshot MATCH + full suite

```
.venv/Scripts/python.exe ../research/week5/capture_snapshot.py --check
MATCH
```

```
.venv/Scripts/python.exe -m pytest -q
235 passed, 1 skipped
```

(223 from the Week 6 CLI baseline + 12 new: 4 in `test_openai_compat.py`, 2 in `test_anthropic.py`, 6 new/extended in `test_cli.py`/`test_offline_by_default.py`.) This plan never touches detectors, Extraction, Ingest, or the graph builder — only `deep/*.py` and `cli.py`.

## Gate 5: structural key-discipline test still passes with the new flags

```python
def test_cli_source_never_defines_an_api_key_option():
    source = Path(cli_module.__file__).read_text(encoding="utf-8")
    assert "api-key" not in source.lower()
    lowered = source.lower()
    for env_name in ("nvidia_api_key", "openai_api_key", "anthropic_api_key"):
        lowered = lowered.replace(env_name, "")
    assert "api_key" not in lowered
```

**Addendum (post-review): this test proved a spelling, not the property.** As originally written it only caught a flag literally named `api-key`/`api_key` — `--judge-secret` or `--auth-token` would have passed it green while introducing exactly the leak vector it claims to close. It is now backed by a shape-based guard, `test_no_cli_option_can_ever_receive_a_raw_secret_value`, which extracts every `--flag` literal declared in `cli.py` and rejects any containing `key`/`secret`/`token`/`password`/`credential`/`auth` **unless it ends in `-env`** — the rule being that a flag may name the environment variable holding a credential, never receive the credential itself. That rule is what makes `--judge-key-env` legitimate without a hardcoded exception.

The guard is itself pinned against synthetic offenders (`test_the_secret_shaped_flag_detector_actually_fires`) and was mutation-checked against the real source — injecting `--judge-secret` into `cli.py`'s actual text makes it fire:

```
real cli.py offenders: []
after injecting --judge-secret: ['--judge-secret']
```

Honest scope even so: this scans flag literals in `cli.py`. A flag assembled at runtime from a variable would evade it. It is a strong structural guard, not a proof.

`--judge-key-env` (not `--judge-api-key-env`) was chosen specifically so the original substring test needs no carve-out for the new flag. One real subtlety found while making this pass: `cli.py`'s own internal parameter/dict-key names had to be `key_env`, not `api_key_env`, and constructor calls into `OpenAICompatJudgeClient`/`AnthropicJudgeClient` had to be positional rather than by keyword (`api_key_env=...`) — those classes' own constructor parameter is legitimately named `api_key_env` (a reasonable name in isolation, and that file isn't scanned by this test), but `cli.py` itself must never contain the literal substring, so it never calls them by that keyword. `test_judge_key_env_flag_name_never_reads_a_key_value_directly` pins the flag name itself.

## Gate 6: `judge_model` bug fixed

`_run_judge` previously called `judge_candidates(...)` without `model=`, so `JudgeVerdict.model` — and therefore the JSON report's `judge_model` field — was `""` on every real `--deep` run, never the actual model name (the bug never showed up in prior gates because those always passed `model=` explicitly when recomputing the "expected" side of a byte-comparison, and `render_terminal` doesn't render `judge_model` at all — only `render_json` does). Fixed by having `_build_judge_client` return `(client, resolved_model)` and threading `resolved_model` into `judge_candidates`. Regression test:

```python
def test_judge_model_is_threaded_into_the_json_report(monkeypatch):
    ...
    result = runner.invoke(app, ["analyze", str(TRACE), "--deep", "--json"])
    parsed = json.loads(result.output)
    assert parsed["judge_model"] == "test-model-xyz"
```

## Honesty boundary (restated here, verbatim in substance, for anyone reading this doc standalone)

The judge's interface is provider-agnostic — a structural fact, proven by the tests above with mocked/recorded clients. The judge's **causal-reasoning quality is validated on exactly one model**: NVIDIA's nemotron (the default), via the differential test in `research/week5/deep-judge-gate.md` — an identical pipeline run twice, only the injected cut varies, control passes, injection fails on exactly the cut fact. `openai`, `anthropic`, and any custom OpenAI-compatible endpoint are structurally supported and pass the same offline/redaction/key-discipline guarantees nvidia does, but **their judgment quality has not been benchmarked**. This is stated plainly in the README, not as a footnote — a provider-agnostic interface is not the same claim as "works equally well everywhere."
