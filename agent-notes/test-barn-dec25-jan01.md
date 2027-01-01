# Rows for what Barn found and fixed from December 25 to January 1

Plan: "go through the last week of Barn development and add new moo conformance tests which pass on Toast based on what we have found/fixed in Barn" (Q), then "pr/merge your work when it goes green" (Q)

- [x] Read the week's Barn pull requests and issues. `gh pr list --repo MongooseMoo/barn --state merged --search "merged:>=2026-12-25"` Done when: each one MOO code can see has a row here, a row already in the suite, or a reason below. | Evidence: the table and the lists below.
- [x] Write the rows. `git status -s src/moo_conformance/_tests` Done when: eleven new files are listed. | Evidence: eleven files.
- [x] Run them on 64-bit and 32-bit Toast 03af4fa with CI's profile. `moo-conformance --server-command=... --oracle-profile-manifest=... --target-profile-manifest=...` Done when: none fails and only rows that need 64-bit integers are skipped. | Evidence: 117 passed on 64-bit; 115 passed and 2 skipped on 32-bit. Both counts include the admission case.
- [x] Give the two templates in `repeated_calls_see_changes` different names and run Toast again. `python -m moo_conformance.lint_duplicates` Done when: the lint names none of the new files and Toast passes. | Evidence: the lint names none of them and the commit hook's lint matches its reviewed baseline of 73 groups; 117 passed on 64-bit, 115 passed and 2 skipped on 32-bit.
- [x] Commit, push and open the pull request. `gh pr create --repo MongooseMoo/moo-conformance-tests` Done when: the pull request exists. | Evidence: pull request 391.
- [x] Merge it once green. `gh pr checks --repo MongooseMoo/moo-conformance-tests --watch` Done when: every check passes and the state is MERGED. | Evidence: every check passed, the three Toast builds included, and GitHub reports MERGED.

## Goal

| File | Barn work it follows |
|---|---|
| `builtins/pcre_match_limit` | #2614, #2616 |
| `builtins/rmatch_long_multibyte_subjects` | #2590, #2599 |
| `builtins/parse_json_malformed` | #2689 |
| `builtins/repeated_calls_see_changes` | #2617, #2622, #2627, #2660, #2662 |
| `builtins/protected_wrapper_arguments` | #2651, #2662 |
| `language/nested_assignments_in_loops` | #2685, #2715 |
| `language/property_assignments_in_loops` | #2688, #2691, #2692 |
| `language/range_loop_sums` | #2650 |
| `language/property_updates_from_many_tasks` | #2634, #2635, #2641, #2645 |
| `objects/chparents_after_property_changes` | #2597, #2606, #2615 |
| `server/checkpoint_pending_finalization` | #2658, #2666 |

## Decisions and why

- Rows for #2600, #2601, #2603, #2604, #2607, #2608, #2609, #2613, #2615, #2625, #2626, #2633,
  #2637, #2660, #2666 and #2684 were already in the suite.
- Open pull requests 382 to 390 hold the rows for #2675 to #2678, #2680 to #2682, #2686 and #2687.
- Left out: #2701 needs a newer Toast than this suite pins. #2643 and the SQLite 64-bit binding are
  options for Mongoose's fork. #2679 concerns a builtin Toast does not register. #2649 compares
  error texts that come from SQLite itself. In #2683 both engines lose the body.

## Surprises

- Barn master of January 1 failed three rows, and its answer is the better one in each, so they were
  corrected after the merge (see `fix-rmatch-character-class.md`). In `pcre_match_limit_no_match` and
  `pcre_match_limit_empty_branch_after_the_limit_in_one_pass` its linear matcher answers where Toast
  raises the match-limit error. In `rmatch_long_subject_negated_class_takes_one_byte` a class takes
  a whole character on Barn and one byte on Toast.
- Three rows fail on Barn from before December 25 and pass now: two in `pcre_match_limit`, and
  `finished_recycle_not_repeated_after_restart`. The pending-value rows pass on both, so they do not
  reproduce #2658.
- Toast merges the literals 0.0 and -0.0 in one program, so the row that needs -0.0 negates a variable.
- The input Barn's fuzzer found for #2614 does not reach the limit on Toast.

## Next step

None.
