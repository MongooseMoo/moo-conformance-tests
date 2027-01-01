"""Score Jev against the two independent reader label sets.

Gold labels are the features both readers agree on. Every (case, feature) the
readers disagree on is listed for a human and left out of the scores.

    uv run python tools/jev_eval_score.py <jev.jsonl> <eval dir> [thresholds.json]

Without thresholds.json the best threshold per feature is chosen on this set;
with it, the given thresholds are scored (use this on the held-out set).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from jev_features import vocabulary

THRESHOLDS = [round(0.05 * i, 2) for i in range(1, 20)]


def read_jsonl(path: Path) -> dict[str, dict]:
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            rows[row["case"]] = row
    return rows


def main() -> None:
    jev = read_jsonl(Path(sys.argv[1]))
    EVAL = Path(sys.argv[2])
    fixed = json.loads(Path(sys.argv[3]).read_text())["thresholds"] if len(sys.argv) > 3 else None
    a, b = {}, {}
    for path in sorted(EVAL.glob("labels-a-*.jsonl")):
        a.update(read_jsonl(path))
    for path in sorted(EVAL.glob("labels-b-*.jsonl")):
        b.update(read_jsonl(path))
    cases = [c for c in EVAL.joinpath("cases.txt").read_text().split() if c in a and c in b]
    features = [n for n, f in vocabulary().items() if f.annotate]

    disputes = []
    report = {"cases_scored": len(cases), "features": {}}
    for feature in features:
        gold = {}
        for case in cases:
            in_a = feature in a[case]["needs"]
            in_b = feature in b[case]["needs"]
            if in_a == in_b:
                gold[case] = in_a
            else:
                disputes.append(
                    {
                        "case": case,
                        "feature": feature,
                        "reader_a": in_a,
                        "reader_b": in_b,
                        "evidence": (a[case] if in_a else b[case]).get("evidence", {}).get(feature),
                        "jev": round(jev[case]["p"].get(feature, 0.0), 3),
                    }
                )
        positives = sum(gold.values())
        sweep = []
        for t in THRESHOLDS:
            tp = sum(1 for c, g in gold.items() if g and jev[c]["p"][feature] >= t)
            fp = sum(1 for c, g in gold.items() if not g and jev[c]["p"][feature] >= t)
            fn = positives - tp
            precision = tp / (tp + fp) if tp + fp else 1.0
            recall = tp / positives if positives else 1.0
            f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
            sweep.append(
                {
                    "t": t,
                    "tp": tp,
                    "fp": fp,
                    "fn": fn,
                    "precision": round(precision, 3),
                    "recall": round(recall, 3),
                    "f1": round(f1, 3),
                }
            )
        if fixed is not None:
            if feature not in fixed:
                continue
            best = min(sweep, key=lambda s: abs(s["t"] - fixed[feature]))
        else:
            best = max(sweep, key=lambda s: (s["f1"], s["precision"], -s["t"]))
        report["features"][feature] = {
            "positives": positives,
            "scored": len(gold),
            "best": best,
            "sweep": sweep,
        }
        print(
            f"{feature:22} pos={positives:3} n={len(gold):3}  best t={best['t']:.2f} "
            f"P={best['precision']:.2f} R={best['recall']:.2f} F1={best['f1']:.2f} "
            f"(tp={best['tp']} fp={best['fp']} fn={best['fn']})"
        )

    agree = sum(1 for c in cases for f in features if (f in a[c]["needs"]) == (f in b[c]["needs"]))
    print(
        f"\nreaders agree on {agree}/{len(cases) * len(features)} case-feature pairs; "
        f"{len(disputes)} disputes"
    )
    (EVAL / "scores.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (EVAL / "disputes.json").write_text(json.dumps(disputes, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
