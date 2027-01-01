"""Ask Jev which vocabulary features each authored YAML test needs.

One-off authoring aid. It sends one OpenRouter Decisions API request per authored
test (a table template counts once) and appends the probabilities to a JSONL file.
It never edits YAML and the harness never runs it; apply_features.py writes the
annotations that a reviewer then commits.

    uv run python tools/jev_features.py --out jev.jsonl [--only cases.txt] [--workers 8]

The API key is read from OPENROUTER_API_KEY or the repo-root .env file.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from moo_conformance.features import vocabulary  # noqa: E402

TESTS_DIR = REPO / "src" / "moo_conformance" / "_tests"
ENDPOINT = "https://openrouter.ai/api/alpha/decisions"
MODEL = "typesafe/jev-1.14"

# A test or table item: its ID, and what Jev and the readers are shown of it.
Item = tuple[str, dict[str, Any]]


def api_key() -> str:
    key = os.environ.get("OPENROUTER_API_KEY")
    if key:
        return key
    env = REPO.parent / "moo-conformance-tests" / ".env"
    for path in (REPO / ".env", env):
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                name, _, value = line.partition("=")
                if name.strip().removeprefix("export ").strip() == "OPENROUTER_API_KEY":
                    return value.strip().strip("'\"")
    raise SystemExit("OPENROUTER_API_KEY is not set and no .env provides it")


def questions() -> dict[str, dict[str, str]]:
    return {
        name: {
            "type": "noul",
            "instructions": (
                f"Does this MOO server conformance test need {feature.description}? "
                "Answer yes only if the test's code, setup, steps or expected results "
                "use it, so that a MOO server without it could not pass the test."
            ),
        }
        for name, feature in vocabulary().items()
        if feature.annotate
    }


def authored_tests() -> Iterator[Item]:
    """Yield (case_id, state) for every authored test, in file order."""
    for path in sorted(TESTS_DIR.rglob("*.yaml")):
        suite = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(suite, dict):
            continue
        rel = path.relative_to(TESTS_DIR).as_posix()
        context = {
            "suite": suite.get("name"),
            "suite_description": suite.get("description", ""),
        }
        if suite.get("setup"):
            context["suite_setup"] = suite["setup"]
        if suite.get("server_db"):
            context["suite_server_db"] = suite["server_db"]
        for test in suite.get("tests") or []:
            yield (
                f"{rel}::{test['name']}",
                {
                    **context,
                    "test_yaml": yaml.safe_dump(test, sort_keys=False, width=100),
                },
            )


def _row_values(row: dict[str, Any] | list[Any], columns: list[str]) -> dict[str, Any]:
    if isinstance(row, dict):
        return {k: v for k, v in row.items() if k != "requires"}
    if len(row) == len(columns) + 1 and isinstance(row[-1], dict):
        row = row[:-1]
    return dict(zip(columns, row))


def _fill(template: dict[str, Any], values: dict[str, Any]) -> str:
    text = yaml.safe_dump(template, sort_keys=False, width=100)
    for key, value in values.items():
        text = text.replace("{" + key + "}", str(value))
    return text


def table_items() -> Iterator[Item]:
    """Yield (item_id, state) for each table template and each of its rows.

    The template item is the test with its placeholders left in; a row item is
    the test with only that row's values filled in. Ids:
    <file>::<template name>::template, ::row<i> (rows), ::axis<a>.row<i> (product).
    """
    for case, state in authored_tests():
        test = yaml.safe_load(state["test_yaml"])
        table = test.get("table")
        if not table:
            continue
        body = {k: v for k, v in test.items() if k != "table"}
        base = {k: v for k, v in state.items() if k != "test_yaml"}
        yield f"{case}::template", {**base, "test_yaml": _fill(body, {})}
        if "rows" in table:
            axes = [("", table.get("columns"), table["rows"])]
        else:
            axes = [
                (f"axis{a}.", axis.get("columns"), axis["rows"])
                for a, axis in enumerate(table["product"])
            ]
        for prefix, columns, rows in axes:
            for i, row in enumerate(rows):
                values = _row_values(row, columns)
                yield f"{case}::{prefix}row{i}", {**base, "test_yaml": _fill(body, values)}


def decide(key: str, state: dict[str, Any], qs: dict[str, dict[str, str]]) -> dict[str, Any]:
    body = json.dumps({"model": MODEL, "state": state, "questions": qs}).encode()
    delay = 1.0
    for attempt in range(6):
        request = urllib.request.Request(
            ENDPOINT,
            data=body,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                answer: dict[str, Any] = json.loads(response.read())
                return answer
        except urllib.error.HTTPError as exc:
            text = exc.read().decode(errors="replace")
            transient = (
                exc.code == 429
                or exc.code >= 500
                or (exc.code == 402 and "openrouter_in_flight_budget" in text)
            )
            if not transient or attempt == 5:
                raise RuntimeError(f"HTTP {exc.code}: {text[:500]}") from exc
            retry_after = exc.headers.get("Retry-After", "")
            wait = float(retry_after) if retry_after.isdigit() else delay
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == 5:
                raise RuntimeError(str(exc)) from exc
            wait = delay
        time.sleep(min(30.0, wait) + random.random())
        delay *= 2
    raise AssertionError("unreachable")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--only", type=Path, help="file of case ids, one per line")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument(
        "--tables",
        action="store_true",
        help="classify each table template and each table row instead of whole tests",
    )
    args = parser.parse_args()

    done = set()
    if args.out.is_file():
        for line in args.out.read_text(encoding="utf-8").splitlines():
            done.add(json.loads(line)["case"])
    only = None
    if args.only:
        only = {line.strip() for line in args.only.read_text().splitlines() if line.strip()}

    work = [
        (case, state)
        for case, state in (table_items() if args.tables else authored_tests())
        if case not in done and (only is None or case in only)
    ]
    print(f"{len(work)} tests to classify ({len(done)} already in {args.out})", flush=True)
    key, qs = api_key(), questions()
    lock = threading.Lock()
    cost = 0.0
    failures = 0

    def run(item: Item) -> None:
        nonlocal cost, failures
        case, state = item
        try:
            result = decide(key, state, qs)
        except RuntimeError as exc:
            with lock:
                failures += 1
                print(f"FAILED {case}: {exc}", flush=True)
            return
        answers = result.get("answers", {})
        record = {
            "case": case,
            "model": result.get("model"),
            "p": {name: answers[name]["noul"] for name in qs if name in answers},
            "usage": result.get("usage"),
        }
        with lock:
            cost += float((result.get("usage") or {}).get("cost") or 0)
            with args.out.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record) + "\n")

    with ThreadPoolExecutor(args.workers) as pool:
        for index, _ in enumerate(pool.map(run, work), 1):
            if index % 200 == 0:
                print(f"{index}/{len(work)} cost so far ${cost:.4f}", flush=True)
    print(f"finished: {len(work) - failures} classified, {failures} failed, cost ${cost:.4f}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
