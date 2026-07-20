"""Secret-shaped and PII-shaped regex/entropy predicates (spec 5.1).

Pure string -> bool/spans functions. No pydantic, no I/O -- kept independent
of the model layer so this module can be unit-tested in isolation and reused
by anything that ever needs a secret-shape check (mirrors the existing bash
gate in research/week3/canary/capture_canary.sh, whose SECRET_PATTERN this
module's named patterns deliberately match, translated to Python re).
"""
from __future__ import annotations

import math
import re
from collections import Counter

# --- Named secret patterns, priority order (checked before the generic
# high-entropy fallback so a recognized key format gets its specific,
# informative tag instead of the generic one). ---
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("nvidia_key", re.compile(r"nvapi-[A-Za-z0-9_-]{20,}")),
    ("openai_key", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    (
        "generic_api_key",
        re.compile(r"api[_-]?key[^A-Za-z0-9]{1,3}[A-Za-z0-9_-]{16,}", re.IGNORECASE),
    ),
    ("bearer_token", re.compile(r"Bearer\s+[A-Za-z0-9._-]{16,}", re.IGNORECASE)),
]

_TOKEN_RUN = re.compile(r"[A-Za-z0-9+/_=-]{32,}")
_MIN_ENTROPY_BITS_PER_CHAR = 4.0


def _shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    counts = Counter(s)
    length = len(s)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _looks_like_secret_token(s: str) -> bool:
    has_lower = any(c.islower() for c in s)
    has_upper = any(c.isupper() for c in s)
    has_digit = any(c.isdigit() for c in s)
    if not (has_lower and has_upper and has_digit):
        return False
    return _shannon_entropy(s) >= _MIN_ENTROPY_BITS_PER_CHAR


def find_high_entropy_tokens(text: str) -> list[tuple[int, int]]:
    """Spans of `text` that look like an unrecognized secret token: >=32
    contiguous base64/base62-shaped chars, mixed upper/lower/digit, and high
    Shannon entropy. Excludes git-SHA-shaped (lowercase-hex-only, no
    uppercase) and short (<32 char) identifier-shaped runs by construction --
    verified against real examples from this project (git SHAs, D2
    candidate_id, UUIDs) in test_patterns.py."""
    spans = []
    for m in _TOKEN_RUN.finditer(text):
        if _looks_like_secret_token(m.group(0)):
            spans.append((m.start(), m.end()))
    return spans


# --- PII patterns: high-confidence regex only. No name detection (would
# strip legitimate facts like "Elena Voss"). No URL/path/project-name
# handling (unbounded scope, explicitly out per spec 5.1). ---

_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"

# Measured on Corpus v1 (research/week6/pii-pattern-corpus-scan-output.txt):
# two systematic false-positive classes, narrowed in response to what was
# actually observed, not guessed ahead of data.
#
# email: Payload.flat_text() concatenates message content as-is, including
# still-JSON-escaped source code (is_json content not decoded at this
# layer -- that decoding is Extraction's job, e.g. structured.py). Escaped
# newlines ("\n\n") appear as literal backslash-n *characters*, so
# "...FastAPI()\n\n@app.post(..." leaves a bare "n" immediately before "@"
# (the tail of the second \n escape), and "n@app.post" reads as a
# local@domain shape. A negative lookbehind rejecting local-parts that
# start immediately after a literal backslash removes this whole class
# without touching genuine emails (which are never preceded by a lone `\`).
#
# ipv4: "0.0.0.0" (the universal bind-all address, from uvicorn/FastAPI
# startup boilerplate -- host="0.0.0.0") and 192.0.2.1 (IANA's TEST-NET-1,
# RFC 5737 -- reserved specifically so it's never a real host, used here in
# example API-docs JSON) are both syntactically valid IPv4 shapes but carry
# no real host information. Excluded by address/range, not just the one
# observed instance, since the reasoning ("never a real host") applies to
# the whole 0.0.0.0 address and the whole 192.0.2.0/24 block alike. The
# other two RFC 5737 ranges (198.51.100.0/24, 203.0.113.0/24) were NOT
# observed in this corpus and are deliberately left unexcluded -- narrow in
# response to data, not ahead of it.
_IPV4_SAFE_PREFIX = r"(?!0\.0\.0\.0\b)(?!192\.0\.2\.)"

PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"(?<!\\)[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("ipv4", re.compile(rf"\b{_IPV4_SAFE_PREFIX}(?:{_OCTET}\.){{3}}{_OCTET}\b")),
    (
        "phone",
        re.compile(
            r"(?<!\d)(?:\+?\d{1,2}[-.\s])?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)"
        ),
    ),
]
