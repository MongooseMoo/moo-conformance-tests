"""Write reader batches for list_addition and string_collections.

Candidates are tests and table items whose MOO code, outside string literals, uses
the + operator, the in operator, or a for loop over anything but a literal list,
map or range. Each reader decides from the text whether the item needs either
feature (see tools/syntax_labels/LABELING.md).

    uv run python tools/syntax_candidates.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from apply_features import code_text, outside_strings  # noqa: E402
from jev_features import authored_tests, table_items  # noqa: E402

OUT = Path(__file__).with_name("syntax_labels")
BATCHES = 2
_PLUS = re.compile(r"(?<![+\-eE])\+(?![+=])")
_IN = re.compile(r"(?<![\w$.:])in(?!\w)")
_FOR_HEADER = re.compile(r"\bfor\s+\w+(\s*,\s*\w+)?\s+in\b")
_FOR_OVER_EXPRESSION = re.compile(r"\bfor\s+\w+(\s*,\s*\w+)?\s+in\s*\((?!\s*[{\[])")


def candidate(text: str) -> bool:
    code = outside_strings(text)
    return bool(
        _PLUS.search(code)
        or _IN.search(_FOR_HEADER.sub("for", code))
        or _FOR_OVER_EXPRESSION.search(code)
    )


def main() -> int:
    OUT.mkdir(exist_ok=True)
    items = []
    for case, state in authored_tests():
        test = yaml.safe_load(state["test_yaml"])
        if not test.get("table") and candidate(code_text(test)):
            items.append({"case": case, "state": state})
    for item_id, state in table_items():
        # A filled row is not always valid YAML, so the item's text is scanned whole.
        if candidate(state["test_yaml"]):
            items.append({"case": item_id, "state": state})
    (OUT / "candidates.jsonl").write_text(
        "".join(json.dumps(i) + "\n" for i in items), encoding="utf-8"
    )
    size = -(-len(items) // BATCHES)
    for b in range(BATCHES):
        chunk = items[b * size : (b + 1) * size]
        (OUT / f"batch-{b:02d}.jsonl").write_text(
            "".join(json.dumps(i) + "\n" for i in chunk), encoding="utf-8"
        )
    print(f"{len(items)} candidates in {BATCHES} batches")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
