# Barn merges batch b: conformance coverage

Goal: classify Barn PRs 1723 1725 1731 1738 1753 1760-1776 as catchable or not by a
conformance test, add YAML cases for uncovered catchable behaviour, and verify them on
managed ToastStunt. Branch test/barn-merges-b. Nothing pushed.

State: done. Every new case passed on Toast in four managed runs (see the end).

File:line references in the Reason column are in the Barn PR diff, pre-fix side.

| PR | Title | Class | Reason | Coverage | Toast |
|----|-------|-------|--------|----------|-------|
| 1723 | Accept the unused full-match range in substitute() | CATCHABLE | builtins/strings.go:1058 `validRange(start, end, false)` rejected the full-match pair {0, -1} with E_INVARG | new: builtins/substitute_validation.yaml::substitute_unused_full_match_range_expands_to_empty | "" ; passed x4 |
| 1725 | Use character positions for string membership | CATCHABLE | vm/op_compare.go:197-203 lowercased both strings and returned a byte offset, so `in` disagreed with index() after a non-ASCII char and `s["b" in s]` raised E_RANGE | new: language/in_operator.yaml::in_string_matches_index_after_non_ascii_prefix | passed x4 (asserts agreement with index(); see Surprises) |
| 1731 | Fix rounding and signed zero in floating-point modulo | CATCHABLE | vm/op_arith.go:292-331 one fmod plus a sign fixup; Toast is fmod(fmod(a, b) + b, b) (signed zero, rounding) | new: builtins/math.yaml::float_modulus_signed_zero_and_rounding | passed x4 |
| 1738 | Discard unpublished fork work when standalone hooks panic | NOT CATCHABLE | recovery after a Go panic in engine/call_verb.go; no MOO program triggers it | - | - |
| 1753 | Preserve distinct Unicode string keys in ordered maps | CATCHABLE | types/map.go:648 ordered the lookup tree with Unicode folding, so É/Ê/é keys were miscounted in iteration (map_flat_test shows the length mismatch) | new: language/map_authority.yaml::non_ascii_case_variant_string_keys_stay_distinct | {3, 1, {1, 2, 3}, 1, 2, 3}; passed x4 |
| 1760 | Group repeated MOO tracebacks in barn_logs | NOT CATCHABLE | log fingerprint attribute and a log CLI | - | - |
| 1761 | Cache function_info signatures in the builtin registry | NOT CATCHABLE | performance, same output | - | - |
| 1762 | Cover the 255-target scatter arity boundary | NOT CATCHABLE | Go test only, no code change | - | - |
| 1763 | Publish coverage membership changes with task rows | NOT CATCHABLE | coverage-session bookkeeping under Barn's transaction retries; Toast has no retries | - | - |
| 1764 | Preserve the raised value in the uncaught error handler | CATCHABLE | engine/task_runtime.go:1006 passed `types.NewErr(result.Error)` as args[1], not the raised value (raise(123) reached the handler as an ERR) | new: language/error_traceback.yaml::uncaught_forked_handler_receives_raised_{integer,string,integer_default_message}_code | passed x4 |
| 1765 | Preserve staged property display names across writes | CATCHABLE | db/store/store_txn_properties.go:107-108 and :677-678 replaced the staged define's name with the write's spelling | new: objects/property_lookup.yaml::property_written_in_defining_task_keeps_defined_case | passed x4 |
| 1766 | Record Mongoose's December 5 delivery queue conflicts | NOT CATCHABLE | benchmark and experiment notes | - | - |
| 1767 | Capture heap allocation metadata from checkpoint fuzz workers | NOT CATCHABLE | fuzz CI tooling | - | - |
| 1768 | Match ToastStunt ANSI tag pass order and gray codes | CATCHABLE | builtins/ansi.go:26-27 mapped [gray]/[grey] to ESC[90m (Toast ESC[1;30m); :57-58 one regex pass with strings.ToLower instead of ordered ASCII-folded passes | new: builtins/parse_remove_ansi.yaml::parse_ansi_gray_and_grey_are_bold_black, parse_ansi_applies_tag_passes_in_order, remove_ansi_applies_tag_passes_in_order, ansi_tags_fold_only_ascii_case | passed x4 |
| 1769 | Run empty command verbs and server hooks as tasks | CATCHABLE | server/input_processor.go:932 printed "[<verb> has no code]" for an empty command verb (and "I couldn't understand that." for an empty huh); engine/task_factory.go:126 failed an empty server hook instead of running it | new: server/input_task_completion.yaml::empty_do_command_command_verb_and_huh_run_silently | passed x4 |
| 1770 | Check Toast-loadable checkpoints in every nightly world comparison | NOT CATCHABLE | CI and scripts | - | - |
| 1771 | Cover same-task visibility after killing a blocked read | NOT CATCHABLE | Barn-side YAML and CI lane only, no Barn code changed | - | - |
| 1772 | Reduce finalization scans when returning from verbs | NOT CATCHABLE | performance | - | - |
| 1773 | Complete root hygiene and protect scratch cleanup | NOT CATCHABLE | repository files and a script | - | - |
| 1774 | Match multiple verb abbreviation markers | CATCHABLE | db/store/store_verbs.go:39 used only the first `*`, so "a*b*c" never matched "abc" (E_VERBNF) | new: builtins/verbs.yaml::verb_lookup_multiple_wildcards | passed x4 |
| 1775 | Match generate_json output for WAIFs, HTML characters, tabs, and floats | CATCHABLE | builtins/json.go:42 EscapeForHTML; :497-500 every \t became \u0009; :247 `%g` floats; :170 E_TYPE for WAIF values | new: builtins/json.yaml::generate_json_leaves_html_characters_literal, generate_json_float_has_15_significant_digits, generate_json_raw_tab_differs_from_binary_tab, generate_json_rejects_waif_values_and_keys | passed x4 |
| 1776 | Match typed receiver display in tracebacks | CATCHABLE | task/traceback.go:49-64 always printed "#<loc>:verb (this == #<this>)", also for inherited, anonymous, primitive and WAIF receivers | new: language/error_traceback.yaml::uncaught_traceback_typed_receiver_{numbered,inherited,anonymous,primitive,waif} | passed x4; the anonymous row ran only with --profile toaststunt (runs 3, 4) |

Existing coverage checked before writing (none asserted the fixed behaviour):
substitute_validation.yaml (rejections only); in_operator.yaml (ASCII only); math.yaml
float_modulus_* (no signed zero); no Unicode map-key case; error_traceback.yaml
uncaught_forked_handler_preserves_custom_message_and_value (E_INVARG code only);
properties_delete_mixed_case.yaml (delete/readd only); parse_remove_ansi.yaml ([gray] only via
remove_ansi); input_task_completion.yaml (do_command returning 0, no empty verbs); verbs.yaml
verb_lookup_wildcard_expands (one `*`); json.yaml generate_json_escape_tab (binary tab only);
error_traceback.yaml uncaught_command_traceback_format (numbered receiver only).

Toast source read: execute.cc:1385-1411 (OP_IN on two strings calls strindex), tasks.cc:811-870
(do_command_task: false do_command result falls back to player, location, dobj, iobj verbs, then
location:huh; output suffix after), list.cc:1600 (chr: bytes 0-255 for wizards, 32-254 otherwise).

## Surprises

- 1725, Toast vs Barn: Toast string positions count bytes. With s = chr(195, 169) + "ab",
  Toast gives index(s, "b") = 4 and "b" in s = 4; Barn's PR asserts characters ({3, 3, "b", 2}).
  The new case asserts only what Toast and fixed Barn share: `in` equals index() (also
  case-insensitively) and s["b" in s] == "b". Pre-fix Barn fails it (byte offset vs character
  index, then E_RANGE).
- Non-ASCII literals sent over the connection never reach Toast: a map key "é" arrived as "".
  The unicode cases therefore build strings with chr() bytes under wizard permission.
- 1768: Barn's Go case "[blinK]" uses KELVIN SIGN (E2 84 AA). Toast does not fold it to k;
  pre-fix Barn did (strings.ToLower). Covered by ansi_tags_fold_only_ascii_case.
- The `anonymous` feature is decided by server_version("features"), which is empty on Toast,
  so without a profile the anonymous traceback row is skipped (runs 1 and 2). It ran and
  passed with --profile toaststunt (runs 3 and 4).
- No case was dropped; no case varied between runs.

## Toast runs (managed, WSL, the given command, -k "capability_admission or <new case names>")

- Run 1: 23 passed, 1 skipped (anonymous row), 14760 deselected.
- Run 2: 23 passed, 1 skipped (anonymous row), 14760 deselected.
- Run 3 (added --profile toaststunt): 24 passed, 14760 deselected.
- Run 4 (added --profile toaststunt), last run of all new cases together:

`=============== 24 passed, 14760 deselected in 236.46s (0:03:56) ===============`
