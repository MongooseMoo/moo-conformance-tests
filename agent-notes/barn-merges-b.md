# Barn merges batch b: conformance coverage

Goal: classify Barn PRs 1723 1725 1731 1738 1753 1760-1776 as catchable/not by a
conformance test; add YAML cases for uncovered catchable behaviour; verify on Toast.

## Findings (appended as found)

Classification from the PR diffs (read via gh pr view/diff):

- 1723 substitute: CATCHABLE. builtins/strings.go:1051 validRange(start,end,false) rejected the
  full-match pair {0,-1} with E_INVARG. Toast (probe server on Test.db) returns "".
- 1725 string `in`: CATCHABLE. vm/op_compare.go:197 lowercased both strings and returned a byte
  offset (strings.Index), so `"b" in "éab"` gave 4. Toast execute.cc:1391 uses strindex.
- 1731 float modulo: CATCHABLE. vm/op_arith.go:289-331 used one fmod plus a sign fixup; Toast
  uses fmod(fmod(a,b)+b,b). Barn added tests/mongoose-conformance/builtins/float_modulo.yaml.
- 1738 standalone hook panic: NOT CATCHABLE. Recovery from a Go panic in engine/call_verb.go;
  no MOO program makes Barn panic by design.
- 1753 map Unicode keys: CATCHABLE. types/map.go:648 ordered the lookup tree with Unicode
  folding, so ["É"->1,"Ê"->2,"é"->3] collapsed/misreported; Toast => {3, {"É","Ê","é"}, {1,2,3}}.
- 1760 barn_logs --group: NOT CATCHABLE. Log fingerprint and a log CLI tool.
- 1761 function_info cache: NOT CATCHABLE. Performance; same output.
- 1762 scatter 255 boundary: NOT CATCHABLE. Go test only, no code change.
- 1763 coverage membership with task rows: NOT CATCHABLE. Barn transaction/commit ordering of
  coverage sessions under retries; Toast has no retries.
- 1764 handle_uncaught_error code: CATCHABLE. engine/task_runtime.go:1006 passed
  NewErr(result.Error) instead of the raised value, so raise(123) reached the handler as an ERR.
- 1765 staged property display name: CATCHABLE. db/store/store_txn_properties.go:107 and :677
  replaced the staged define's name with the write's spelling, so add_property(o,"MyProp")
  then o.myprop = 2 in the same task left properties(o) == {"myprop"}.
- 1766 conflict census: NOT CATCHABLE. Benchmark and experiment notes.
- 1767 fuzz heap metadata: NOT CATCHABLE. CI fuzz tooling.
- 1768 ANSI tags: CATCHABLE. builtins/ansi.go:42 mapped [gray]/[grey] to ESC[90m (Toast
  ESC[1;30m) and replaced tags in one regex pass instead of Toast's ordered passes.
- 1769 empty verbs: CATCHABLE. server/input_processor.go:932 printed "[<verb> has no code]" for
  an empty command verb; engine/task_factory.go:126 failed an empty server hook instead of
  running it (returns 0).
- 1770 Toast-loadable checkpoints nightly: NOT CATCHABLE. CI.
- 1771 kill reading task visibility: NOT CATCHABLE. Adds a Barn-side YAML and CI lane; no Barn
  code changed.
- 1772 finalization scans: NOT CATCHABLE. Performance.
- 1773 root hygiene: NOT CATCHABLE. Repository files and a script.
- 1774 multiple abbreviation markers: CATCHABLE. db/store/store_verbs.go:39 used only the
  first `*`, so "a*b*c" never matched "abc" (E_VERBNF).
- 1775 generate_json: CATCHABLE. builtins/json.go:42 escaped HTML chars, :499 turned every tab
  into \u0009, :247 used %g floats, :170 gave E_TYPE for WAIFs.
- 1776 traceback receiver: CATCHABLE. task/traceback.go:53-64 always printed
  "(this == #<this>)" and "#<loc>" even for anonymous/primitive/waif receivers.

Coverage search (src/moo_conformance/_tests):
- 1723: substitute_validation.yaml covers rejections only; no {0,-1} full-match case.
- 1725: language/in_operator.yaml has ASCII string cases only; no non-ASCII position case.
- 1731: builtins/math.yaml float_modulus_* use 15.0 % 4.0 etc.; no signed zero or rounding case.
- 1753: no Unicode map key case found.
- 1764: language/error_traceback.yaml uncaught_forked_handler_preserves_custom_message_and_value
  uses raise(E_INVARG, ...) only; no non-error code.
- 1765: properties_delete_mixed_case.yaml covers delete/readd; no add-then-write in one task.
- 1768: parse_remove_ansi.yaml checks [gray] only through remove_ansi; no escape value, no pass order.
- 1769: server/input_task_completion.yaml has do_command returning 0; no empty verbs.
- 1774: builtins/verbs.yaml verb_lookup_wildcard_expands covers one `*` only.
- 1775: builtins/json.yaml generate_json_escape_tab covers binary tab ~09 -> \u0009 only.
- 1776: language/error_traceback.yaml covers numbered `this == loc` only.
- Toast execute.cc:1391 OP_IN for two strings calls strindex (so string `in` is Toast behaviour).
- Toast tasks.cc:836-860 do_command_task: do_command result false -> find verb on player,
  location, dobj, iobj, then location:huh; suffix printed after.

Toast observations (probe server on Test.db port 9871, and managed runs):
- Toast string positions count bytes: index(chr(195,169)+"ab","b") = 4, "b" in it = 4,
  length(chr(195,169)) = 2. Barn's PR 1725 asserts character positions ({3, 3, "b", 2}).
  The new case asserts what both agree on: `in` equals index() and indexes the matched char.
- Non-ASCII literals sent over the connection do not reach Toast (map key "é" arrived as ""),
  so the new unicode cases build strings with chr() bytes as wizard.
- First managed run: substitute and float modulo cases passed; in/map failed only because of
  the literal problem above (rewritten).
