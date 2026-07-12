from __future__ import annotations

import re
import sys
from pathlib import Path

from trace_utils import load_spans

_INDEX_RE = re.compile(r"\.(\d+)\.")
_NEAR_OLD_DEFAULT_LIMIT = 120  # OTel SDK's own default OTEL_ATTRIBUTE_COUNT_LIMIT is 128


def check(path: str) -> bool:
    ok = True
    for span in load_spans(Path(path)):
        indices = sorted(
            {int(m.group(1)) for attr in span.get("attributes", []) if (m := _INDEX_RE.search(attr["key"]))}
        )
        if indices and indices != list(range(indices[0], indices[-1] + 1)):
            print(f"GAP: {path} span={span.get('name')!r} indices={indices} — attributes were dropped")
            ok = False
        count = len(span.get("attributes", []))
        if count >= _NEAR_OLD_DEFAULT_LIMIT:
            print(f"NEAR CAP: {path} span={span.get('name')!r} attribute_count={count}")
            ok = False
    return ok


if __name__ == "__main__":
    all_ok = all(check(p) for p in sys.argv[1:])
    print("OK" if all_ok else "FAILED — see above")
    sys.exit(0 if all_ok else 1)
