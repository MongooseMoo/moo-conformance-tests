# Labeling brief: multiple_inheritance

You are deciding, for each MOO server conformance test (YAML), whether it needs
multiple inheritance. Judge each test yourself from its text.

Input: one JSONL file. Each line is `{"case": ..., "state": {...}}`. `state.test_yaml`
is the test; `suite_setup` / `suite_server_db` / `suite_description` are its suite
context. ToastStunt source is at `C:/Users/Q/src/toaststunt/src` if you need it.

The feature: objects whose parent is given as a list. A server that lacks it has
only a single parent per object: create(OBJ), chparent(OBJ, OBJ), parent(OBJ). It
has no create() taking a LIST of parents, no chparents(), and no parents().

Question for each test: would a MOO server without multiple inheritance be unable
to pass this test? Notes:
- In `steps:` run lines, text like `{parent}` or `{child}` is the runner pasting a
  captured value (usually one object), not a MOO list.
- If the test expects an error that a single-parent server would also return for
  that call (for example E_TYPE for a list argument), the test does not need the
  feature.
- Calling parents() or chparents() at all needs the feature, unless the test only
  checks that the call fails in a way a server without them would also fail.

Output: create your output file in your first tool calls, then append one line per
test as you decide it:

    {"case": "<case id>", "needs": true|false, "evidence": "<short quote from the test>"}
