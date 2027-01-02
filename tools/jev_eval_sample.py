"""Build the Jev eval set: authored tests sampled so every feature has examples.

The patterns below only choose which tests enter the sample; they are not labels.
Labels come from independent readers (tools/jev_eval/labels-*.jsonl).

    uv run python tools/jev_eval_sample.py --out tools/jev_eval
"""

from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path

from jev_features import authored_tests

from moo_conformance.features import vocabulary

HINTS = {
    "maps": r"->|mapkeys|mapvalues|mapdelete|maphaskey|\bMAP\b",
    "waifs": r"new_waif|\.:|\bWAIF\b",
    "anonymous": r"anonymous|\bANON\b|create\([^)]*, *1\)",
    "booleans": r"\btrue\b|\bfalse\b|\bBOOL\b",
    "bitwise_operators": r"&\.|\|\.|\^\.|<<|>>|~[0-9a-z(]",
    "index_extensions": r"\[\^",
    "for_key_value": r"for \w+, *\w+ in",
    "multiple_inheritance": r"parents\(|chparents|create\(\{",
    "primitive_prototypes": r"_proto|\"\w*\":\w+\(|\}:\w+\(",
    "unicode": r"[^\x00-\x7f]|\\u[0-9a-fA-F]{4}",
    "64bit": r"\d{10,}|2147483647|9223372036854775807|64bit",
}
PER_FEATURE = 10
RANDOM = 80
SEED = 20261122


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--exclude", type=Path, help="cases.txt of an earlier sample")
    args = parser.parse_args()
    assert set(HINTS) == {n for n, f in vocabulary().items() if f.annotate}

    tests = dict(authored_tests())
    if args.exclude:
        for case in args.exclude.read_text(encoding="utf-8").split():
            tests.pop(case, None)
    rng = random.Random(args.seed)
    chosen: dict[str, None] = {}
    for name, pattern in HINTS.items():
        matches = [c for c, s in tests.items() if re.search(pattern, json.dumps(s))]
        rng.shuffle(matches)
        for case in [c for c in matches if c not in chosen][:PER_FEATURE]:
            chosen[case] = None
    rest = [c for c in tests if c not in chosen]
    rng.shuffle(rest)
    for case in rest[:RANDOM]:
        chosen[case] = None

    args.out.mkdir(parents=True, exist_ok=True)
    cases = list(chosen)
    (args.out / "cases.txt").write_text("\n".join(cases) + "\n", encoding="utf-8")
    with (args.out / "cases.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for case in cases:
            stream.write(json.dumps({"case": case, "state": tests[case]}) + "\n")
    print(f"{len(cases)} eval cases written to {args.out}")


if __name__ == "__main__":
    main()
