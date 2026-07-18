from __future__ import annotations

import json
from typing import Protocol

import xxhash

from perpetrator.deep.prompt import build_judge_prompt
from perpetrator.models import JudgeVerdict, JudgedCandidate, RootCauseHypothesis


class JudgeClient(Protocol):
    """The judge's entire dependency on the outside world: one string in, one
    string out. Deliberately this narrow so the judge's substance (prompt,
    parsing, caching, ambiguity handling) is testable with zero network, and
    so the provider stays a reversible decision."""

    def complete(self, prompt: str) -> str: ...


def _cache_key(prompt: str) -> str:
    """Spec 3.3 caches verdicts by hash of the payload material. The judge is
    called once per candidate SET rather than per pair -- the task is
    comparative, ranking N candidates against one failure -- so the key
    hashes the whole request's payload material instead of one pair's. Same
    principle, generalized to a set; documented in spec 3.3, not implicit."""
    return xxhash.xxh64_hexdigest(prompt)


def _parse(raw: str) -> tuple[list[JudgedCandidate], bool, str | None]:
    """Parse the model's JSON answer. Anything unparseable is an honest 'no
    verdict' -- never a guessed one. Tolerates a reasoning model wrapping the
    object in prose by taking the outermost braces."""
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        return [], False, "judge returned no parseable JSON object"
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return [], False, "judge returned malformed JSON"
    try:
        ranked = [JudgedCandidate(**item) for item in data.get("ranked", [])]
    except (TypeError, ValueError):
        return [], False, "judge returned a ranking with unexpected fields"
    if not ranked:
        return [], False, data.get("abstention_reason") or "judge ranked no candidates"
    return ranked, bool(data.get("decisive", False)), data.get("abstention_reason")


def judge_candidates(
    candidates: list[RootCauseHypothesis],
    failure_description: str,
    client: JudgeClient,
    cache: dict[str, str] | None = None,
    model: str = "",
) -> JudgeVerdict:
    """Rank D2's corruption candidates by semantic relevance to the failure.

    Token economy (spec 3.3) holds by construction: D2 only emits candidates
    whose handoff causally reaches a downstream failure. Verdicts are cached
    by payload hash. Never called from the default analysis path (spec 4.8).
    """
    if not candidates:
        return JudgeVerdict(model=model)

    prompt = build_judge_prompt(candidates, failure_description)
    key = _cache_key(prompt)

    if cache is not None and key in cache:
        ranked, decisive, reason = _parse(cache[key])
        return JudgeVerdict(ranked=ranked, decisive=decisive, abstention_reason=reason, model=model, cached=True)

    raw = client.complete(prompt)
    if cache is not None:
        cache[key] = raw
    ranked, decisive, reason = _parse(raw)
    return JudgeVerdict(ranked=ranked, decisive=decisive, abstention_reason=reason, model=model, cached=False)
