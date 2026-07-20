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
