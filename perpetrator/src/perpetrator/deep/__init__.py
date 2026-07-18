"""The --deep semantic layer (spec 3.3 / 4.5): an LLM judge that picks among
D2's deterministic corruption candidates by MEANING.

Nothing in this package is imported by the default analysis path. `perp
analyze` without --deep performs zero network calls (spec 4.8) -- enforced by
tests/deep/test_offline_by_default.py, not by convention.
"""
