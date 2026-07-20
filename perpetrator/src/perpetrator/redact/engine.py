"""The single composed redact_text() function -- the one place all secret
and PII patterns are combined, in a fixed priority order. Everything at the
output boundary (boundary.py's model walkers, and later Reporter/--json)
calls this and only this."""
from __future__ import annotations

from perpetrator.redact.patterns import PII_PATTERNS, SECRET_PATTERNS, find_high_entropy_tokens

# Secrets before PII: a secret-shaped string should never be mis-tagged as
# PII by coincidence, and secrets are the hard blocker (spec 5.1).
_STATIC_PATTERNS = SECRET_PATTERNS + PII_PATTERNS


def redact_text(text: str) -> str:
    """Replace every secret- or PII-shaped substring in `text` with a
    `[REDACTED:<name>]` tag. Named patterns (nvidia_key, openai_key, email,
    ...) are applied first, in priority order, so a recognized shape gets
    its specific tag. The generic high-entropy fallback runs last, over
    whatever text remains, catching secret-shaped tokens with no known
    prefix -- and will never re-match a span already replaced by a named
    pattern, since replacement already happened."""
    for name, pattern in _STATIC_PATTERNS:
        text = pattern.sub(f"[REDACTED:{name}]", text)

    spans = find_high_entropy_tokens(text)
    if not spans:
        return text
    out = []
    cursor = 0
    for start, end in spans:
        out.append(text[cursor:start])
        out.append("[REDACTED:high_entropy_token]")
        cursor = end
    out.append(text[cursor:])
    return "".join(out)
