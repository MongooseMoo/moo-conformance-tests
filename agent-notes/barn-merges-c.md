# Barn merges batch c: PRs 1777-1800 into conformance tests

## Goal
Turn Barn PRs 1777-1800 into shared conformance tests where the fix is observable.

## Findings (appended as each PR is read)

| PR | Title | Class | Reason | Coverage / new tests | Toast |
|----|-------|-------|--------|----------------------|-------|
| 1777 | Preserve anonymous receiver identity in finished task records | CATCHABLE | engine/lag_callback.go:49 | builtins/finished_tasks_records.yaml::anonymous_receiver_is_nothing | passed twice on SAVE_FINISHED_TASKS=15 Toast with profile; skipped on stock (no finished_tasks) |
| 1778 | Match floatstr precision handling at the signed 32-bit boundary | CATCHABLE | builtins/math.go:284-287 | builtins/math.yaml::floatstr_precision_caps_at_21, floatstr_precision_is_narrowed_to_signed_32_bits | passed twice |
| 1779 | Preserve the queued verb name of forks created by eval() | CATCHABLE | vm/control.go:166 | builtins/queued_tasks_row_verb.yaml::pending_fork_created_in_eval_row_is_input_to_eval | passed twice |
| 1781 | Match chr termination and simplex error handling | CATCHABLE | builtins/math.go:397-400, 582 | builtins/chr.yaml::chr_result_ends_at_first_nul, chr_validates_arguments_after_first_nul; audit/divergence_utility_builtins.yaml::simplex_noise_checks_coordinate_types_before_dimension_count | passed twice |
| 1783 | Match MOO word assertions, stacked quantifiers, and bracket expressions | CATCHABLE | builtins/strings.go:1162-1214 | match_percent_escapes.yaml::percent_w_excludes_underscore, word_boundaries_at_buffer_edges_and_interior_transitions; match_rmatch.yaml::stacked_quantifiers_are_greedy; match_char_class_percent.yaml::posix_class_spelling_is_literal_members, reversed_and_dash_ranges, ranges_use_folded_endpoints_when_case_is_ignored | passed twice |
| 1787 | Match MOO numeric string conversions | CATCHABLE | builtins/types.go:122-140; sqlite_raw.go:36-97 | basic/types.yaml::toint_string_decimal_prefix_and_whitespace, toint_string_overflow_clamps, tofloat_string_sign_and_whitespace, toobj_string_prefix_and_whitespace | passed twice |
| 1788 | Match MOO Boolean and integer equality inside collections | CATCHABLE | builtins/types.go:292-330; builtins/lists.go:264 | language/equality.yaml::bool_int_equality_inside_lists_and_membership, bool_int_map_equality_pairs_keys_in_order, bool_int_map_keys_stay_distinct, bool_int_map_equality_string_case_and_other_key_types | passed twice |
| 1792 | Report the child task ID in queued fork variables | CATCHABLE | task/task.go:1502-1517 | builtins/queued_tasks_waiting_variables.yaml::pending_fork_variable_holds_child_task_id | passed twice |
| 1794 | Match Toast optional capture group results | CATCHABLE | builtins/pcre.go:167, 339 | builtins/pcre_anchor_and_capture_semantics.yaml::unmatched_optional_groups_in_single_match, optional_groups_vary_across_repeated_matches, participating_empty_groups_differ_from_unmatched_groups | passed twice |
| 1796 | Match MOO WAIF verb prefix dispatch | CATCHABLE | vm/op_verb.go:193 | language/waif.yaml::waif_verb_call_prepends_one_colon_to_supplied_name | passed twice |
| 1780 | Record checkpoint publication timings on the original Mongoose snapshot | NOT CATCHABLE | experiment notes only | - | - |
| 1782 | Speed up list and short-string reverse | NOT CATCHABLE | performance; values matched before and after | - | - |
| 1784 | Record the Mongoose completion baseline and workload gate | NOT CATCHABLE | docs/experiment | - | - |
| 1785 | Reduce repeated lookups in property builtins | NOT CATCHABLE | performance refactor; workloads returned Toast's values before and after | - | - |
| 1786 | Speed up case-insensitive single-byte string searches | NOT CATCHABLE | performance | - | - |
| 1789 | Reduce JSON builtin allocations | NOT CATCHABLE | allocations | - | - |
| 1790 | Record Barn workload follow-ups and Linux GC measurements | NOT CATCHABLE | GC/history retirement internals, measurements | - | - |
| 1791 | Reduce allocations in hash and binary decoding builtins | NOT CATCHABLE | allocations; all probes matched Toast on both builds | - | - |
| 1793 | Speed up string equality and scalar list operations | NOT CATCHABLE | performance; the packed-path defect in its note existed only on the PR branch | - | - |
| 1795 | Record Mongoose TCP terminal goodput on Barn and Toast | NOT CATCHABLE | benchmark scripts/docs | - | - |
| 1797 | Use bounded literal rendering for toliteral() | NOT CATCHABLE | allocations; same 28 literal cases passed before and after | - | - |
| 1798 | Speed up integer and keyed list sorting | NOT CATCHABLE | performance; all Barn results identical before and after | - | - |
| 1799 | Bound caught tracebacks and avoid copying callers stacks | NOT CATCHABLE | performance; its stack_observation.yaml regression is not reported failing before | - | - |
| 1800 | Reduce allocations in hierarchy traversals | NOT CATCHABLE | allocations; results matched Toast before and after | - | - |

### Catchable details
- 1777: engine/lag_callback.go:49 set receiver #-1 only when this was TYPE_OBJ anonymous, so anonymous `this` leaked its synthetic ID as receiver. No existing case (finished_tasks_records.yaml covers only a numbered receiver). New: builtins/finished_tasks_records.yaml::anonymous_receiver_is_nothing.
- 1778: builtins/math.go:284-287 rejected precision > 20 and used the full 64-bit precision. Existing: math.yaml::floatstr_negative_precision only. New: builtins/math.yaml::floatstr_precision_caps_at_21, floatstr_precision_is_narrowed_to_signed_32_bits.
- 1779: vm/control.go:166 (old executeFork) copied the eval frame's empty stored name, so a fork made in eval() listed "" in queued_tasks() field 7. Existing queued_tasks_row_verb.yaml covers a suspended eval, not a fork created in eval. New: builtins/queued_tasks_row_verb.yaml::pending_fork_created_in_eval_row_is_input_to_eval.
- 1781: builtins/math.go:397-400 dropped chr(0) bytes instead of ending the string; math.go:582 returned E_TYPE for >4 dims before type-checking coordinates. Existing: audit/divergence_numeric_string_edges.yaml::chr_zero_returns_empty_string (chr(0) alone only). New: builtins/chr.yaml::chr_result_ends_at_first_nul, chr_validates_arguments_after_first_nul; audit/divergence_utility_builtins.yaml::simplex_noise_checks_coordinate_types_before_dimension_count.
- 1783: builtins/strings.go:1162-1214 (old translateMOOPattern) used RE2 word classes and passed stacked quantifiers and bracket ranges through. New: match_percent_escapes.yaml::percent_w_excludes_underscore, word_boundaries_at_buffer_edges_and_interior_transitions; match_rmatch.yaml::stacked_quantifiers_are_greedy; match_char_class_percent.yaml::posix_class_spelling_is_literal_members, reversed_and_dash_ranges, ranges_use_folded_endpoints_when_case_is_ignored.
- 1787: builtins/types.go:122-140 (old toint) used strings.TrimSpace + strconv; sqlite_raw.go:36-97 toastParseNumber/Float rejected trailing tabs etc. differently. Existing: basic/types.yaml toint(" 42 "), tofloat("0x1p2") only. New: basic/types.yaml::toint_string_decimal_prefix_and_whitespace, toint_string_overflow_clamps, tofloat_string_sign_and_whitespace, toobj_string_prefix_and_whitespace.
- 1788: builtins/types.go:292-330 (old equal) and Value.Equal required same-tag ints/bools in nested values and re-sorted map pairs. No existing case. New: language/equality.yaml::bool_int_equality_inside_lists_and_membership, bool_int_map_equality_pairs_keys_in_order, bool_int_map_keys_stay_distinct, bool_int_map_equality_string_case_and_other_key_types.
- 1792: task/task.go:1502-1517 listed the parent's captured locals for a pending fork, so field 11 held 999/unbound instead of the child ID. No existing case. New: builtins/queued_tasks_waiting_variables.yaml::pending_fork_variable_holds_child_task_id.
- 1794: builtins/pcre.go:167 emitted every group (unmatched unnamed included); pcre.go:339 gave unmatched named groups an empty position. No existing case. New: builtins/pcre_anchor_and_capture_semantics.yaml::unmatched_optional_groups_in_single_match, optional_groups_vary_across_repeated_matches, participating_empty_groups_differ_from_unmatched_groups.
- 1796: vm/op_verb.go:193 prepended ':' only if the name lacked one, so w:(":foo")() ran :foo, not ::foo. No existing case (waif.yaml has wildcard/catch-all dispatch only). New: language/waif.yaml::waif_verb_call_prepends_one_colon_to_supplied_name.

### Toast run 1 (stock build-release, instructed command)
26 passed, 1 skipped (finished_tasks_records.yaml::anonymous_receiver_is_nothing). Skip causes: stock Toast has no finished_tasks (SAVE_FINISHED_TASKS off), and without --profile the `anonymous` feature is read from server_version("features"), which Toast reports empty.

## Surprises
- No Toast-vs-Barn disagreement: every Barn expectation used passed on Toast. No case dropped; none varied between runs.
- 1783: Toast's %w excludes underscore (Barn's PR title says "ASCII word constituents"; its YAML and Toast agree).
- Stock Toast cannot run the 1777 case. /tmp/barn-1688-toast/moo in WSL was built by Barn's agent with -DBACKGROUND_TEST=1 -DSAVE_FINISHED_TASKS=15 (config log), the same flags CI's toast-conformance-core.yml uses. Without a profile the case still skips (anonymous feature probe); verified with a scratch copy of profiles/toaststunt.yaml adding finished_tasks: [0, 0].

## Last Toast run

Stock build-release, instructed command, all 27 selected (run 2):
`========= 26 passed, 1 skipped, 14760 deselected in 207.69s (0:03:27) ==========` (skip: Requires builtin: finished_tasks). Run 1 was identical: 26 passed, 1 skipped.

/tmp/barn-1688-toast/moo (SAVE_FINISHED_TASKS=15) with scratch profile, capability_admission or finished_tasks_records, two runs:
`=============== 8 passed, 14779 deselected in 239.68s (0:03:59) ================`
`=============== 8 passed, 14779 deselected in 359.19s (0:05:59) ================`
