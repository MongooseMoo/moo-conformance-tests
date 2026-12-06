"""Derive _db/Portable.db from the bundled Test.db for engines without switch_player().

Two exact edits, nothing else:
- the three login verbs end with `return o;` (the standard LambdaMOO login
  contract) instead of `switch_player(player, o); return;`;
- the evaluator verb's flags go from 88 to 93 (adds read and execute), which
  engines that read verb code under the caller's permissions need.

    uv run python tools/make_portable_db.py
"""

from __future__ import annotations

from pathlib import Path

DB_DIR = Path(__file__).resolve().parents[1] / "src" / "moo_conformance" / "_db"
LOGIN = "\nswitch_player(player, o);\nreturn;\n"
EVALUATOR = "\neval\n3\n88\n-2\n"


def main() -> None:
    database = (DB_DIR / "Test.db").read_text(encoding="ascii")
    if database.count(LOGIN) != 3 or database.count(EVALUATOR) != 1:
        raise SystemExit("Test.db no longer has the expected login and evaluator definitions")
    database = database.replace(LOGIN, "\nreturn o;\n").replace(EVALUATOR, "\neval\n3\n93\n-2\n")
    (DB_DIR / "Portable.db").write_text(database, encoding="ascii", newline="\n")
    print(f"wrote {DB_DIR / 'Portable.db'}")


if __name__ == "__main__":
    main()
