Plan: "Read Toast's source to establish exactly what it does (including recycled_objects() and later create() results), then: (1) write a conformance test in moo-conformance-tests that passes on the managed WSL Toast oracle and fails on Barn, committed on its own; (2) make the smallest Barn fix so it passes, keeping MVCC correctness (`go test -race ./db/store ./engine`); (3) run the focused managed conformance selection on Barn (keep capability_admission in the selection, per AGENTS.md)."

- [x] Read Toast's create/anonymous source: `git -C /root/src/toaststunt show origin/master:src/db_objects.cc` Done when the lowering rule is known | Evidence: db_objects.cc:97-101 db_set_last_used_objid stops at num_objects == last; objects.cc:389-410 and db_objects.cc:425-430 call it after an anonymous create and after a failed db_change_parents.
- [x] Toast-green: `make conformance-toast CONFORMANCE_SUITE=<this worktree> K=create_lowers_empty_top_slot CONFORMANCE_PATHS=_tests/builtins/create_lowers_empty_top_slot.yaml` (in WSL, from the Barn checkout) Done when every selected test passes | Evidence: "6 passed, 2 deselected in 27.30s" (capability_admission + 5).
- [x] Barn-red: `make conformance CONFORMANCE_SUITE=<this worktree> K=create_lowers_empty_top_slot CONFORMANCE_PATHS=_tests/builtins/create_lowers_empty_top_slot.yaml` on Barn master 64b29ca1 Done when the four lowering tests fail | Evidence: "4 failed, 2 passed"; e.g. expected ['E_INVARG', -1, 1], got ['E_INVARG', 0, 0]. anonymous_create_keeps_live_top_object passes on both and stays as coverage.
- [x] Commit the test alone and open the PR: `gh pr create --repo MongooseMoo/moo-conformance-tests --base main` Done when the PR URL exists. | Evidence: https://github.com/MongooseMoo/moo-conformance-tests/pull/348; Barn pins the test commit.

# Goal
Conformance coverage for Toast lowering max_object() by one when the top slot is recycled, after an anonymous create() or a create() whose parent change fails.

# State
Test written, Toast-green, Barn-red. Barn fix: MongooseMoo/barn branch fix/anonymous-create-max-object.

# Decisions and why
Values are relative to the created object (toint differences), so the tests do not depend on Test.db's object count or on earlier tests' leftovers.
