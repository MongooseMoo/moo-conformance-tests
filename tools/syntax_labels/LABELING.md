# Labeling brief: list_addition and string_collections

You are deciding, for each MOO server conformance test (YAML), whether it needs
either of two ToastStunt language extensions. Judge each item yourself from its text.

Input: one JSONL file. Each line is `{"case": ..., "state": {...}}`. `state.test_yaml`
is the item; `suite_setup` / `suite_server_db` / `suite_description` are its suite
context. An item whose id ends `::template` is a table template (placeholders such as
`{kind}` unfilled); `::row<i>` or `::axis<a>.row<i>` is one table row filled into the
template (other placeholders may stay unfilled). An unfilled `{placeholder}` needs
nothing. In `steps:` run lines, `{name}` is the runner pasting a captured value.
ToastStunt source is at `C:/Users/Q/src/toaststunt/src` (execute.cc handles `+`,
`in` and `for`) if you need to check what a construct does.

The features. A server without them is LambdaMOO: `+` adds numbers and concatenates
strings only, `in` takes only a LIST on its right, and `for x in (...)` iterates
only over a LIST. Anything else raises E_TYPE there.

- list_addition: the `+` operator with a LIST operand: concatenating lists
  (`{1} + {2}` gives `{1, 2}`) or appending a value (`{1, 2} + 3` gives `{1, 2, 3}`).
- string_collections: a STRING used as a collection: `in` with a STRING on its right
  (`"b" in "abc"`), or a `for` loop over a STRING (`for c in ("abc")`).

Question for each item and each feature: would a MOO server without the feature be
unable to pass this item? Yes only if the item's code actually evaluates such an
expression and the item depends on its result succeeding. Notes:
- Work out operand types from the code: a variable assigned a list is a list.
- If the item expects the E_TYPE (or other error) that a LambdaMOO server would
  also raise, the item does not need the feature.
- `+` between numbers or between strings, `x in {list}`, `for x in [a..b]` and
  `for x in ({list})` need neither feature. Maps are a separate feature: `in` or
  `for` over a MAP is not string_collections.

Output: create your output file in your first tool call, then append one line per
item as you decide it (never hold results for one final write):

    {"case": "<case id>", "needs": ["list_addition", ...], "evidence": {"list_addition": "<short quote>"}}

`needs` lists only the features the item needs (empty list if none), with one short
quote from the item as evidence for each.
