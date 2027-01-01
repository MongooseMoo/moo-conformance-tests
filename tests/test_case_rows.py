"""Readers for the annotation tools' JSONL files."""

from __future__ import annotations

import runpy
from pathlib import Path

ROWS = runpy.run_path(str(Path(__file__).parents[1] / "tools" / "case_rows.py"))


def test_read_rows_skips_blank_lines_and_keeps_the_last_row_of_a_case(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    path.write_text(
        '{"case": "a", "p": 1}\n\n{"case": "b", "p": 2}\n{"case": "a", "p": 3}\n', encoding="utf-8"
    )

    assert ROWS["read_rows"](path) == {"a": {"case": "a", "p": 3}, "b": {"case": "b", "p": 2}}


def test_read_labels_joins_one_readers_batches(tmp_path: Path) -> None:
    for name, case in [("labels-a-1", "x"), ("labels-a-2", "y"), ("labels-b-1", "z")]:
        (tmp_path / f"{name}.jsonl").write_text(f'{{"case": "{case}"}}\n', encoding="utf-8")

    assert set(ROWS["read_labels"](tmp_path, "a")) == {"x", "y"}
    assert set(ROWS["read_labels"](tmp_path, "b")) == {"z"}
