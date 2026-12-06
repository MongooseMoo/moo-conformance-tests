# Labeling brief for the Jev eval

You are labeling MOO server conformance tests (YAML) with the language/server
features each one needs. Your labels are the ground truth that a classifier is
scored against, so judge each test yourself from its text. Do not look at any
file named `jev-*.jsonl` and do not run any classifier.

Input: one JSONL file of table items. Each line is `{"case": ..., "state": {...}}`. An item is one table template (id ends `::template`, placeholders such as `{kind}` left unfilled) or one table row (that row's values filled into the template; other placeholders may stay unfilled). Judge only the text shown: an unfilled `{placeholder}` needs nothing.
`state.test_yaml` is the item; `suite_setup` / `suite_server_db` / `suite_description` are its suite
context. MOO is the LambdaMOO/ToastStunt language. ToastStunt source is at
`C:/Users/Q/src/toaststunt/src` if you need to check what a construct is.

For each test and each feature below, answer: would a MOO server that lacks this
feature be unable to pass this test? Yes only if the test's code, setup, steps,
or expected results actually use the feature. A test that only expects 1 or 0 from
a comparison does not need booleans. A test that happens to mention a word in a
description does not need the feature.

Features:
- maps: the MAP value type: map literals such as [1 -> "a"] or the empty map [], the MAP type constant, map indexing or assignment, iterating over a map, parse_json() returning objects as maps, or builtins that take or return maps (mapkeys, mapvalues, mapdelete, maphaskey, and option maps passed to builtins such as listen())
- waifs: WAIF values: new_waif(), reading or writing waif properties with the .: syntax, calling verbs on waifs, the WAIF type constant, or typeof() returning WAIF
- anonymous: anonymous objects: creating an object with the anonymous flag (create(..., 1) or a create() argument list that makes an anonymous object), the ANON type constant, or operations on anonymous object references
- booleans: the BOOL value type: the true or false literals, the BOOL type constant, typeof() returning BOOL, or a result that is expected to be a boolean value rather than the integers 0 or 1
- bitwise_operators: the bitwise operators &. |. ^. ~ << or >>
- index_extensions: the ^ index marker meaning the first element inside an index or range expression, such as x[^] or x[^..$]
- for_key_value: two-variable for loops such as for value, key in (collection), which bind both the element and its index or key
- multiple_inheritance: objects whose parent is given as a list: create() with a list of parents (including a one-element or empty list), chparents(), the parents() builtin, or inheritance order across several parents
- primitive_prototypes: calling verbs on non-object values through the primitive prototype objects ($str_proto, $list_proto, $int_proto, $float_proto, $map_proto and similar), such as "abc":length(), {}:foo() or 5:bar()
- unicode: strings containing non-ASCII characters (UTF-8 text in literals, results, or connection input and output)
- 64bit: 64-bit integers: values or results outside the range -2147483648 to 2147483647, or behaviour that depends on integers being 64 bits wide

Output: create your output file in your first few tool calls, then append one line
per test as you finish it (never hold results for one final write):

    {"case": "<case id>", "needs": ["maps", ...], "evidence": {"maps": "<short quote from the test>"}}

`needs` lists only the features the test needs (empty list if none). Give one short
quote from the test as evidence for each feature in `needs`.
