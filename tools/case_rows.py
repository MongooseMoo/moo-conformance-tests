"""Read the JSONL files that hold one row per test or table item, keyed by "case"."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def read_rows(path: Path) -> dict[str, dict[str, Any]]:
    """Every row of one file, by its case ID."""
    rows = (
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    )
    return {row["case"]: row for row in rows}


def read_labels(directory: Path, reader: str) -> dict[str, dict[str, Any]]:
    """Every row one reader ("a" or "b") wrote, over all of a directory's batches."""
    rows: dict[str, dict[str, Any]] = {}
    for path in sorted(directory.glob(f"labels-{reader}-*.jsonl")):
        rows.update(read_rows(path))
    return rows
