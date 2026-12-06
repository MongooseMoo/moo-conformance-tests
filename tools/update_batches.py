"""Write reader batches for cases that changed since the annotation inputs were made.

Takes the lists from tools/changed_cases.py and writes batch-update.jsonl into
- tools/table_labels for every changed table item;
- tools/mi_labels for changed non-table tests that call create() with a list,
  parents(), chparent() or chparents() (the multiple_inheritance candidate rule);
- tools/syntax_labels for changed tests and table items that are syntax candidates.
Readers then write labels-a-update.jsonl and labels-b-update.jsonl beside each batch.

    uv run python tools/update_batches.py changed-tests.txt changed-tables.txt
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

TOOLS = Path(__file__).parent
sys.path.insert(0, str(TOOLS))
from apply_features import code_text  # noqa: E402
from jev_features import authored_tests, table_items  # noqa: E402
from syntax_candidates import candidate  # noqa: E402

_MI = re.compile(r"(?<![\w$:.])(create\s*\(\s*\{|parents\s*\(|chparents?\s*\()")


def write(directory: str, items: list[dict]) -> None:
    path = TOOLS / directory / "batch-update.jsonl"
    path.write_text("".join(json.dumps(i) + "\n" for i in items), encoding="utf-8")
    print(f"{directory}: {len(items)} items")


def main() -> int:
    tests = set(Path(sys.argv[1]).read_text(encoding="utf-8").split())
    tables = set(Path(sys.argv[2]).read_text(encoding="utf-8").split())
    table_batch, mi_batch, syntax_batch = [], [], []
    for case, state in authored_tests():
        if case not in tests:
            continue
        text = code_text(yaml.safe_load(state["test_yaml"]))
        if _MI.search(text):
            mi_batch.append({"case": case, "state": state})
        if candidate(text):
            syntax_batch.append({"case": case, "state": state})
    for item, state in table_items():
        if item not in tables:
            continue
        table_batch.append({"case": item, "state": state})
        if candidate(state["test_yaml"]):
            syntax_batch.append({"case": item, "state": state})
    write("table_labels", table_batch)
    write("mi_labels", mi_batch)
    write("syntax_labels", syntax_batch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
