from __future__ import annotations

from perpetrator.redact.engine import redact_text


def test_redacts_nvidia_key():
    text = "config: {'api_key': 'nvapi-FAKEkeyForTestingOnly1234567890ABCxyz'}"
    out = redact_text(text)
    assert "nvapi-FAKEkeyForTestingOnly1234567890ABCxyz" not in out
    assert "[REDACTED:nvidia_key]" in out


def test_redacts_email_and_preserves_surrounding_text():
    text = "Contact elena.voss@example.com about the beryllium prism spec."
    out = redact_text(text)
    assert "elena.voss@example.com" not in out
    assert "[REDACTED:email]" in out
    assert "beryllium prism spec" in out


def test_redacts_high_entropy_fallback_token():
    text = "raw dump: token=Zx8pQwLm3vRtYbNc7HjKd2FgWs9EoAiU end"
    out = redact_text(text)
    assert "Zx8pQwLm3vRtYbNc7HjKd2FgWs9EoAiU" not in out
    assert "[REDACTED:high_entropy_token]" in out


def test_named_pattern_wins_over_generic_fallback_for_same_string():
    text = "nvapi-FAKEkeyForTestingOnly1234567890ABCxyz"
    out = redact_text(text)
    assert out == "[REDACTED:nvidia_key]"
    assert "high_entropy_token" not in out


def test_leaves_plain_technical_prose_untouched():
    text = "IV's optical path uses a beryllium prism, part DN-4412."
    assert redact_text(text) == text


def test_empty_string():
    assert redact_text("") == ""
