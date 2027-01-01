"""List tests and table items that are new or changed between two suite trees.

Annotation inputs (Jev results, reader labels) exist per case. After the suites
change, only the cases listed here need new inputs.

    uv run python tools/changed_cases.py OLD_TESTS_DIR --tests out-tests.txt --tables out-tables.txt
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import jev_features  # noqa: E402


def snapshot(tests_dir: Path) -> tuple[dict[str, str], dict[str, str]]:
    saved = jev_features.TESTS_DIR
    jev_features.TESTS_DIR = tests_dir
    try:
        tests = {
            case: state["test_yaml"]
            for case, state in jev_features.authored_tests()
            if not yaml.safe_load(state["test_yaml"]).get("table")
        }
        tables = {item: state["test_yaml"] for item, state in jev_features.table_items()}
    finally:
        jev_features.TESTS_DIR = saved
    return tests, tables


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("--tests", required=True, type=Path)
    parser.add_argument("--tables", required=True, type=Path)
    args = parser.parse_args()
    old_tests, old_tables = snapshot(args.old)
    new_tests, new_tables = snapshot(jev_features.TESTS_DIR)
    tests = [c for c, text in new_tests.items() if old_tests.get(c) != text]
    tables = [c for c, text in new_tables.items() if old_tables.get(c) != text]
    args.tests.write_text("".join(c + "\n" for c in tests), encoding="utf-8")
    args.tables.write_text("".join(c + "\n" for c in tables), encoding="utf-8")
    print(f"{len(tests)} changed tests, {len(tables)} changed table items")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
