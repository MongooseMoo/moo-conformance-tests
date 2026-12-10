# Barn merges batch d -> conformance tests

PRs: 1802 1803 1804 1806 1808 1809 1810 1811 1815 1816 1817 1821 1824 1826 1827 1904 1907 1912

## Findings (appended as found)

Classification pass (from `gh pr view`/`gh pr diff`):

- NOT CATCHABLE (perf/alloc/CI/fixture/internal): 1804 (alloc in is_member/slice), 1806 (verb_code cache),
  1808 (WAIF alloc), 1809 (pcre_replace speed), 1810 (players() cache), 1811 (map equality speed),
  1816 (property slot reuse speed), 1817 (internal determinism catalog), 1824 (list literal fast path),
  1904 (txn map reuse, lazy E_PROPNF value; same results), 1907 (goodput CI job), 1912 (fixture pin).
- CATCHABLE: 1802, 1803, 1815, 1821, 1826, 1827.
- Coverage grep:
  - 1803 delete_property on anonymous -> E_TYPE: no existing case (delete_property_* and
    property_definition_anonymous_* only delete from numbered parents).
  - 1815 nonfinite fork delay: none (only server/nonfinite_float_checkpoint_restart forks with 0).
  - 1821 renumber rewrites other objects' owners in the same task: none (renumber_staged_writes
    checks only the moved object's own owner; objects.yaml renumber_basic has no owner checks).
  - 1826 WAIF overrides vs class lifetime: waif_class_property_rename_delete covers rename/delete
    of the definition but not chparent/recycle parent/recycle-or-renumber class/recreate.
  - 1827 typed caller in create/recycle callbacks: builtin_callback_context and
    recycle_exit_callback_context drive callbacks only from numbered objects.
  - 1802 selected verb's debug flag for command verbs and server hooks: none found.

Toast run 1 (377 s): 17 passed, 5 skipped. Passed: renumber_owner_reads (3), waif_class_lifetime (13),
capability_admission. Skipped (reason being checked): delete_property_anonymous_receiver,
typed_callback_caller, nonfinite_fork_delay (2), selected_verb_metadata.
Skip reason: "Requires feature: anonymous / fork / command_dispatch". Without a profile these
features come from server_version("features"), which stock Toast leaves empty
(test_conformance.py:220-221, _SERVER_VERSION_FEATURES). So the given command skips them; they
are verified only with `--profile toaststunt` added (profiles/toaststunt.yaml declares them true).

Toast run 2 (with --profile toaststunt, the 5 skipped + admission): 6 passed (385 s).
typed_callback_caller asserts Toast's [1, []] for the raising-recycle cleanup case.
