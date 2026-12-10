# Barn merges batch d -> conformance tests

PRs: 1802 1803 1804 1806 1808 1809 1810 1811 1815 1816 1817 1821 1824 1826 1827 1904 1907 1912

## Results

Line numbers are in the PR diff's new file (`gh pr diff N --repo MongooseMoo/barn`).

| PR | Title | Class | Reason | Coverage | Toast |
|---|---|---|---|---|---|
| 1802 | Preserve selected verb metadata when launching input tasks | CATCHABLE | engine/task_runtime.go:847-853 (old): the launched frame's debug flag came from `FindVerb(this, typed verb name)`, the first name match, not the verb the server selected (the command matcher, or the callable `do_command`/`do_login_command`). A d-flagged selected verb then ran as non-debug, so `try ... except` in it caught nothing | new server/selected_verb_metadata.yaml::command_and_hooks_use_selected_verb_debug_flag | pass x3 (profile) |
| 1803 | Reject anonymous receivers in delete_property() | CATCHABLE | builtins/properties.go:315: `isObjectRef` accepted anonymous objects; Toast gives E_TYPE | new builtins/delete_property_anonymous_receiver.yaml::delete_property_rejects_anonymous_receiver_before_lookup | pass x3 (profile) |
| 1804 | Avoid allocations in map membership and string-key slice | NOT CATCHABLE | allocation only; same results | - | - |
| 1806 | Reuse formatted verb_code() output for unchanged source | NOT CATCHABLE | output cache, same results | - | - |
| 1808 | Reduce allocations when creating registered WAIFs | NOT CATCHABLE | allocation only | - | - |
| 1809 | Reuse compiled patterns for ASCII pcre_replace() | NOT CATCHABLE | speed; 90 differential results already matched Toast before | - | - |
| 1810 | Reuse the committed players list between membership changes | NOT CATCHABLE | players() cache; results matched Toast before | - | - |
| 1811 | Compare aligned integer-valued map pairs directly | NOT CATCHABLE | equality speed; results matched Toast before | - | - |
| 1815 | Match Toast fork deadlines for nonfinite floats | CATCHABLE | engine/task_factory.go:276-289: `StartAfter(now, NaN/+Inf)` gave a wrong deadline; Toast queues at now + INT64_MIN seconds, so the child runs once the parent yields | new fork/nonfinite_fork_delay.yaml::nonfinite_fork_delay_queues_at_minimum_offset_or_raises, ::nonfinite_fork_delay_children_run_after_parent_yields | pass x3 (profile) |
| 1816 | Reuse local property slots in writing transactions | NOT CATCHABLE | transaction speed; results matched Toast | - | - |
| 1817 | Declare the determinism of every builtin descriptor | NOT CATCHABLE | Barn-internal descriptor catalog | - | - |
| 1821 | Carry renumbered owners into the calling transaction | CATCHABLE | db/store/store_lifecycle.go:391-414: owner rewrites on other objects were not carried into the calling transaction, so reads in the same task after `renumber()` saw old owners | new builtins/renumber_owner_reads.yaml::renumber_rewrites_other_owners_in_same_task, ::renumber_rewrites_staged_moving_owner, ::renumber_rewrites_staged_recycled_owner | pass x3 |
| 1824 | Avoid transient singleton allocation in simple list literals | NOT CATCHABLE | VM fast path, same results | - | - |
| 1826 | Reconcile WAIF overrides on class property access | CATCHABLE | vm/op_property.go:277-318: WAIF reads/writes did not reconcile overrides with the class (overrides survived a lost definition; a WAIF whose class was recycled and recreated read the new class) | new builtins/waif_class_lifetime.yaml: waif_override_after_{reparent,define,recycle_parent,delete_definition}_{read,unread}, waif_override_after_delete_and_reconstruct_name_unread, waif_with_{recycled,renumbered}_class_is_invalid, waif_class_recreated_after_{read,unread} (13 cases) | pass x3 |
| 1827 | Preserve typed callers in synchronous builtin callbacks | CATCHABLE | engine/call_verb.go:813 (old): callback `caller` was `NewObj(caller)`, so an anonymous, WAIF or primitive invoker became an object number | new builtins/typed_callback_caller.yaml::create_and_recycle_callbacks_see_typed_caller | pass x3 (profile) |
| 1904 | Cut per-slice and caught-error costs in long read-heavy commands | NOT CATCHABLE | txn map reuse, validation skip, lazy E_PROPNF value: same observable results | - | - |
| 1907 | Gate fixture re-pins on goodput | NOT CATCHABLE | CI job | - | - |
| 1912 | Pin the Mongoose fixture to the 2026-12-06 checkpoint | NOT CATCHABLE | fixture pin | - | - |

"(profile)": the case needs a feature (anonymous, fork/tasks, command_dispatch) that the harness
reads from `server_version("features")` when no profile is given (test_conformance.py:220-221).
Stock Toast returns an empty list there, so the command in the brief, which has no profile, skips
these cases. They were verified with `--profile toaststunt` added (profiles/toaststunt.yaml sets
them true). Without the profile, the 5 skipped cases are not verified.

Existing coverage checked, none asserting these behaviours:
- 1803: delete_property_* and property_definition_anonymous_* only delete from numbered objects.
- 1815: only server/nonfinite_float_checkpoint_restart forks, with a 0 delay.
- 1821: renumber_staged_writes checks only the moved object's own owner.
- 1826: waif_class_property_rename_delete covers rename/delete of the definition only.
- 1827: builtin_callback_context and recycle_exit_callback_context call builtins only from numbered objects.
- 1802: no case with two same-name hook or command verbs that differ in the d flag.

## Surprises

- 1827 Toast vs Barn: Barn's own regression (tests/mongoose-conformance/builtins/typed_callback_caller.yaml
  in the PR) expects the location's exitfunc to run after a recycle verb raises and the caller
  catches it (`[1, [1, type]]`, with the comment "Barn retains its synchronous cleanup callback").
  Toast does not call it: `args[1].callback_caller` stays `{}`. Our case asserts Toast's `[1, []]`,
  so Barn as merged fails that part of it. The PR body itself says Toast skips the callback.
- The given run command (no `--profile`) skips 5 of the 22 new cases on stock Toast. See above.
- No case was dropped; every case gave the same result on every Toast run.
- The cases for 1802, 1803, 1815, 1821, 1826 and 1827 adapt Barn's own regression YAML from the PR.
  1803 keeps only the anonymous-receiver case: the diff (properties.go:315) changes nothing for
  numbered receivers, so Barn's numbered-receiver case passed before the fix and catches nothing.

## Runs

Run 1 (no profile, all new cases + capability_admission): 17 passed, 5 skipped.
Run 2 (--profile toaststunt, the 5 skipped + admission): 6 passed.
Run 3 (--profile toaststunt, all new cases + capability_admission): 22 passed, 14760 deselected in 414.68s (0:06:54)
Run 4 (same): 22 passed, 14760 deselected in 336.63s (0:05:36)

Last Toast run of all new cases together:
`=============== 22 passed, 14760 deselected in 336.63s (0:05:36) ===============`
