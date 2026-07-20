"""The output boundary: the one place RootCauseHypothesis/JudgeVerdict --
the two model types spec 3.3/3.4/4.5 name as final analysis output -- get
their free-text fields passed through redact_text() before anything
(Reporter, --json, --dot) is allowed to serialize them.

Never mutates its input: every function returns a fresh model via
model_copy(update=...). Detectors keep operating on full, unredacted
content upstream of this module -- redaction only happens here, once,
right before data would leave the engine."""
from __future__ import annotations

from perpetrator.models import Evidence, JudgedCandidate, JudgeVerdict, RootCauseHypothesis
from perpetrator.redact.engine import redact_text


def redact_report_config(config: dict) -> dict:
    """Redact every string inside the report's metadata dict.

    Not a model walker like the rest of this module, because `config` is
    free-form: `perp analyze` puts Ingest's parsing metadata there, whose
    warnings embed repr()'d exceptions -- and a pydantic ValidationError's
    repr contains the offending INPUT VALUE, so trace content can reach the
    report through this field. It was the one output path that skipped the
    boundary. Non-string values (counts, flags) pass through untouched, and
    the input dict is never mutated."""
    def walk(value: object) -> object:
        if isinstance(value, str):
            return redact_text(value)
        if isinstance(value, dict):
            return {k: walk(v) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v) for v in value]
        return value

    return {k: walk(v) for k, v in config.items()}


def redact_evidence(evidence: Evidence) -> Evidence:
    return evidence.model_copy(update={"quote": redact_text(evidence.quote)})


def redact_hypothesis(hypothesis: RootCauseHypothesis) -> RootCauseHypothesis:
    return hypothesis.model_copy(
        update={
            "narrative": redact_text(hypothesis.narrative),
            "evidence": [redact_evidence(e) for e in hypothesis.evidence],
        }
    )


def redact_hypotheses(hypotheses: list[RootCauseHypothesis]) -> list[RootCauseHypothesis]:
    return [redact_hypothesis(h) for h in hypotheses]


def redact_judged_candidate(candidate: JudgedCandidate) -> JudgedCandidate:
    return candidate.model_copy(update={"reasoning": redact_text(candidate.reasoning)})


def redact_verdict(verdict: JudgeVerdict) -> JudgeVerdict:
    return verdict.model_copy(
        update={
            "ranked": [redact_judged_candidate(c) for c in verdict.ranked],
            "abstention_reason": (
                redact_text(verdict.abstention_reason)
                if verdict.abstention_reason is not None
                else None
            ),
        }
    )
