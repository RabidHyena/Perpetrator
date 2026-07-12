from __future__ import annotations

import json
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

# Force UTF-8 on Windows console so Unicode chars in captured LLM output don't crash printing.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from compare_handoff import MIN_BLOCK_SIZE, completion_text, match_ratio, prompt_text
from trace_utils import agent_of, load_spans

# Investigates architect -> file_generator fan-out handoffs, where the plain
# compare_handoff.py forward metric (completion(architect) vs prompt(file_generator))
# under-measures carried content: architect's JSON plan is *sliced* per file, so any single
# generator's prompt only ever receives a fraction of architect's full completion by design.
# Three complementary views, per pair:
#   1. direct  — architect's file_manifest[path] JSON entry vs the generator's prompt
#                (strongest evidence: exploits the known JSON structure directly)
#   2. inverse — fraction of the generator prompt's *variable* part (after stripping the
#                boilerplate shared across every file_generator call in the run) that is
#                covered by matching blocks from architect's *full* completion
#   3. forward — the original compare_handoff.py metric, included for contrast


def find_llm_children(spans: list[dict], agent_name: str) -> list[dict]:
    agent_spans = [s for s in spans if agent_of(s) == agent_name]
    results = []
    for a in agent_spans:
        parent_id = a.get("parentSpanId")
        siblings = [
            s for s in spans if s.get("parentSpanId") == parent_id and "chat" in (s.get("name") or "").lower()
        ]
        results.extend(siblings)
    return results


def strip_shared_blocks(target: str, siblings: list[str], min_block_size: int = MIN_BLOCK_SIZE) -> str:
    """Remove substrings of `target` that also appear (as matching blocks) in any sibling
    file_generator prompt from the same run, isolating the file-specific "variable part"
    from the generator-prompt template/boilerplate shared by every call in the run."""
    covered = [False] * len(target)
    for sib in siblings:
        matcher = SequenceMatcher(None, target, sib, autojunk=False)
        for b in matcher.get_matching_blocks():
            if b.size >= min_block_size:
                for i in range(b.a, b.a + b.size):
                    covered[i] = True
    return "".join(ch for ch, is_covered in zip(target, covered) if not is_covered)


_FILE_TO_GENERATE_RE = re.compile(r"File to generate:\s*\n\s*Path:\s*(\S+)")


def guess_file_path(prompt: str, manifest_paths: list[str]) -> str | None:
    """Every file_generator prompt embeds a 'Full Project Interface Reference' listing
    ALL files (so every filename appears in every prompt) — the target file is only
    identifiable from the explicit 'File to generate: / Path: X' marker near the end."""
    m = _FILE_TO_GENERATE_RE.search(prompt)
    if m and m.group(1) in manifest_paths:
        return m.group(1)
    return None


def main(path: str, show_example_for: str | None = None) -> None:
    spans = load_spans(Path(path))
    architect_llms = find_llm_children(spans, "architect")
    if not architect_llms:
        print("no architect LLM span found")
        return
    architect_completion_raw = completion_text(architect_llms[0])

    try:
        architect_json = json.loads(architect_completion_raw)
        file_manifest = architect_json.get("file_manifest", [])
    except json.JSONDecodeError:
        architect_json = None
        file_manifest = []

    manifest_by_path = {f["path"]: f for f in file_manifest} if file_manifest else {}
    manifest_paths = list(manifest_by_path.keys())

    fg_llms = find_llm_children(spans, "file_generator")
    fg_prompts = {s["spanId"]: prompt_text(s) for s in fg_llms}

    print(f"=== {path} ===")
    print(f"architect completion: {len(architect_completion_raw)} chars, JSON parsed: {architect_json is not None}")
    print(f"file_manifest entries: {manifest_paths}")
    print(f"{len(fg_llms)} file_generator calls\n")

    for span in fg_llms:
        sid = span["spanId"]
        target_prompt = fg_prompts[sid]
        matched_path = guess_file_path(target_prompt, manifest_paths)
        siblings = [p for other_id, p in fg_prompts.items() if other_id != sid]
        variable_part = strip_shared_blocks(target_prompt, siblings)

        forward_ratio, _ = match_ratio(completion_text(architect_llms[0]), target_prompt)

        if variable_part:
            inverse_ratio, inverse_excerpts = match_ratio(variable_part, architect_completion_raw)
        else:
            inverse_ratio, inverse_excerpts = 0.0, []

        direct_ratio = None
        if matched_path and matched_path in manifest_by_path:
            # Compare the manifest entry's plain field VALUES, not a JSON-serialized dict —
            # the generator prompt echoes description/exports/imports as prose, not JSON.
            entry = manifest_by_path[matched_path]
            section_text = " ".join(str(v) for v in entry.values())
            direct_ratio, _ = match_ratio(section_text, target_prompt)

        direct_str = f"{direct_ratio:.2%}" if direct_ratio is not None else "n/a (no manifest match)"
        print(
            f"{sid[:8]} file={matched_path or '?'}: forward={forward_ratio:.2%}  "
            f"inverse(variable-part)={inverse_ratio:.2%} (variable={len(variable_part)}/{len(target_prompt)} chars)  "
            f"direct(manifest-section)={direct_str}"
        )

        if show_example_for and matched_path == show_example_for:
            print(f"\n--- worked example: {matched_path} ---")
            print(f"generator prompt: {len(target_prompt)} chars")
            print(f"variable part (after stripping template shared with siblings): {len(variable_part)} chars")
            print(f"template stripped: {len(target_prompt) - len(variable_part)} chars\n")

            print("Uncovered part of the VARIABLE part (in generator prompt, not from architect):")
            matcher = SequenceMatcher(None, variable_part, architect_completion_raw, autojunk=False)
            covered = [False] * len(variable_part)
            for b in matcher.get_matching_blocks():
                if b.size >= MIN_BLOCK_SIZE:
                    for i in range(b.a, b.a + b.size):
                        covered[i] = True
            uncovered_variable = "".join(ch for ch, c in zip(variable_part, covered) if not c)
            print(f"  ({len(uncovered_variable)} chars): {uncovered_variable[:500]}\n")

            if matched_path in manifest_by_path:
                print("Corresponding file_manifest section (Architect's per-file spec):")
                print(" ", json.dumps(manifest_by_path[matched_path], ensure_ascii=False)[:500], "\n")

            print("Part of Architect's FULL completion NOT covered by this generator's variable part")
            print("(expected: other files' manifest entries / arch_plan prose):")
            matcher2 = SequenceMatcher(None, architect_completion_raw, variable_part, autojunk=False)
            covered2 = [False] * len(architect_completion_raw)
            for b in matcher2.get_matching_blocks():
                if b.size >= MIN_BLOCK_SIZE:
                    for i in range(b.a, b.a + b.size):
                        covered2[i] = True
            uncovered_architect = "".join(ch for ch, c in zip(architect_completion_raw, covered2) if not c)
            print(f"  ({len(uncovered_architect)} chars, showing first 800): {uncovered_architect[:800]}\n")


if __name__ == "__main__":
    example = sys.argv[2] if len(sys.argv) > 2 else None
    main(sys.argv[1], example)
