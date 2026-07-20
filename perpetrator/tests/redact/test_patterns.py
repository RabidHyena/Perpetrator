from __future__ import annotations

from perpetrator.redact.patterns import PII_PATTERNS, SECRET_PATTERNS, find_high_entropy_tokens


def _names_matched(text: str) -> set[str]:
    return {name for name, pattern in SECRET_PATTERNS if pattern.search(text)}


def test_nvidia_key_matched():
    text = "config: {'api_key': 'nvapi-FAKEkeyForTestingOnly1234567890ABCxyz'}"
    assert "nvidia_key" in _names_matched(text)


def test_openai_style_key_matched():
    text = "OPENAI_API_KEY=sk-FAKEtestonlykeyabcdefghijklmnop"
    assert "openai_key" in _names_matched(text)


def test_aws_access_key_matched():
    text = "aws_access_key_id = AKIAFAKEKEY123456789"
    assert "aws_access_key" in _names_matched(text)


def test_bearer_token_matched():
    text = "Authorization: Bearer FAKEtoken1234567890abcdefghijklmno"
    assert "bearer_token" in _names_matched(text)


def test_generic_api_key_assignment_matched():
    text = 'api_key="ZZfaketoken0000111122223333444455556666"'
    assert "generic_api_key" in _names_matched(text)


def test_plain_prose_no_match():
    text = "The draft mentions the Kestrel Mk-IV's laser is rated class 1M."
    assert _names_matched(text) == set()


def test_high_entropy_token_catches_mixed_case_secret():
    text = "raw dump: {'token': 'Zx8pQwLm3vRtYbNc7HjKd2FgWs9EoAiU'}"
    spans = find_high_entropy_tokens(text)
    assert spans, "expected at least one high-entropy span"
    start, end = spans[0]
    assert "Zx8pQwLm3vRtYbNc7HjKd2FgWs9EoAiU" in text[start:end]


def test_high_entropy_ignores_git_sha():
    # Real SHA from this project's own history (match_structured escape-mismatch fix).
    text = "fixed by commit 38d6588e1a2b3c4d5e6f7890abcdef1234567890"
    assert find_high_entropy_tokens(text) == []


def test_high_entropy_ignores_short_candidate_id():
    # Real D2 candidate_id shape from research/week5/fixtures/chain_inject_verdict.json
    text = "candidate_id: eqJFQeSBVN0=->A7q1eZKnnSo="
    assert find_high_entropy_tokens(text) == []


def test_high_entropy_ignores_uuid():
    text = "request_id=550e8400-e29b-41d4-a716-446655440000"
    assert find_high_entropy_tokens(text) == []


def _pii_names_matched(text: str) -> set[str]:
    return {name for name, pattern in PII_PATTERNS if pattern.search(text)}


def test_email_matched():
    assert "email" in _pii_names_matched("contact: elena.voss@example.com for details")


def test_ipv4_matched():
    assert "ipv4" in _pii_names_matched("collector reachable at 10.42.7.19 on port 4318")


def test_ipv4_does_not_match_short_version_string():
    # version strings are 2-3 dotted parts, never exactly 4 -- must not false-positive
    assert "ipv4" not in _pii_names_matched("requires python>=3.11, orjson>=3.10")


def test_phone_matched():
    assert "phone" in _pii_names_matched("call the vendor at (415) 555-0182 first")


def test_phone_does_not_match_event_id_or_cost_figure():
    assert _pii_names_matched("tokens_in=4155550182, cost_usd=0.0042") == set()


def test_pii_does_not_match_technical_prose():
    text = "IV's optical path uses a beryllium prism, part DN-4412."
    assert _pii_names_matched(text) == set()


def test_email_ignores_escaped_newline_before_decorator():
    # Real false positive measured on Corpus v1 (week2-fix-1-bookmarks.json):
    # still-JSON-escaped source code leaves a literal backslash-n before "@",
    # e.g. "...FastAPI()\n\n@app.post(...". The bare "n" right before "@"
    # must not read as a local part.
    text = 'Response\\n\\napp = FastAPI()\\n\\n@app.post("/bookmarks", status_code=201)'
    assert "email" not in _pii_names_matched(text)


def test_ipv4_ignores_bind_all_address():
    assert "ipv4" not in _pii_names_matched('uvicorn.run(app, host="0.0.0.0", port=8000)')


def test_ipv4_ignores_rfc5737_documentation_range():
    assert "ipv4" not in _pii_names_matched('"ip": "192.0.2.1", "user_agent": "Mozilla"')
