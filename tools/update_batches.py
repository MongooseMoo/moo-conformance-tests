"""Write reader batches for cases that changed since the annotation inputs were made.

Takes the lists from tools/changed_cases.py and writes batch-NAME.jsonl into
- tools/table_labels for every changed table item;
- tools/mi_labels for changed non-table tests that call create() with a list,
  parents(), chparent() or chparents() (the multiple_inheritance candidate rule);
- tools/syntax_labels for changed tests and table items that are syntax candidates.
Readers then write labels-a-NAME.jsonl and labels-b-NAME.jsonl beside each batch.
NAME must be new: an existing batch already has its readers' labels.

    uv run python tools/update_batches.py changed-tests.txt changed-tables.txt NAME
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


def write(directory: str, name: str, items: list[dict[str, object]]) -> None:
    print(f"{directory}: {len(items)} items")
    if not items:
        return
    path = TOOLS / directory / f"batch-{name}.jsonl"
    path.write_text("".join(json.dumps(i) + "\n" for i in items), encoding="utf-8")


def main() -> int:
    tests = set(Path(sys.argv[1]).read_text(encoding="utf-8").split())
    tables = set(Path(sys.argv[2]).read_text(encoding="utf-8").split())
    name = sys.argv[3]
    for directory in ("table_labels", "mi_labels", "syntax_labels"):
        if (TOOLS / directory / f"batch-{name}.jsonl").exists():
            raise SystemExit(f"tools/{directory}/batch-{name}.jsonl exists; choose a new NAME")
    table_batch: list[dict[str, object]] = []
    mi_batch: list[dict[str, object]] = []
    syntax_batch: list[dict[str, object]] = []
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
    write("table_labels", name, table_batch)
    write("mi_labels", name, mi_batch)
    write("syntax_labels", name, syntax_batch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
