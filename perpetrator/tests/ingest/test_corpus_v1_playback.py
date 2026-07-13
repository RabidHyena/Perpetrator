from pathlib import Path

from perpetrator.ingest import parse_trace_file

CORPUS = Path(__file__).parent.parent.parent.parent / "research" / "week2" / "corpus"


def test_every_corpus_v1_trace_parses_cleanly():
    trace_files = [f for f in CORPUS.glob("*.json") if f.name != "manifest.json"]
    assert len(trace_files) >= 10, "Corpus v1 must have 10+ traces per spec 7"
    for f in trace_files:
        result = parse_trace_file(f)
        assert len(result.events) > 0, f"{f.name} produced zero Events"
