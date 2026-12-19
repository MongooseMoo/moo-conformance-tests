Plan: "yup, your ordering. take care of the stuff you can/should take care of, subagents for the rest"

- [x] Prove the new json.yaml and sqlite_toast_parity.yaml cases on the pinned WSL Toast oracle: `make conformance-toast CONFORMANCE_SUITE=<this worktree> K='generate_json_infinite or sqlite_open_leaves_schema'` (from the Barn worktree); Done when all five pass on Toast | Evidence: 6 passed (5 new + capability_admission), 14934 deselected, Toast /root/src/toaststunt/build-release/moo
- [x] Check them on Barn with its fix: `make conformance-k CONFORMANCE_SUITE=<this worktree> K='generate_json_infinite or sqlite_open_leaves_schema'`; Done when all five pass on Barn release/fuzz-toast-differential | Evidence: 6 passed, 14934 deselected
- [x] Commit the two YAML files and this note: `git commit` with named paths; Done when git status shows nothing of mine uncommitted | Evidence: committed together with this note; the commit was then amended to drop the two SQLite cases (Decisions)

# release/barn-fuzz-toast-differential

## Goal

Durable Toast truth found while resolving Barn's ToastDifferential issue #1144 (Barn branch release/fuzz-toast-differential, its note agent-notes/release-fuzz-toast-differential.md).

## Decisions and why

- generate_json with an infinite float: Toast's yajl_gen_double refuses NaN and the infinities and bf_generate_json raises E_INVARG (src/json.cc); a float map key is value_to_literal text, so an infinite embedded-types key is "inf.0|float". SQLite's `SELECT 1e999` is the way to hold an infinity in a MOO value; tofloat("1e999") raises E_INVARG.
- The two sqlite_toast_parity.yaml cases (sqlite_open_leaves_schema_for_first_statement_vdbe_limit, _column_limit) passed on Toast and were dropped before publication. They pin SQLite 3.40.1's schema-read timing, not Toast's: 3.40.1 reads the schema only for a statement that needs it, SQLite 3.54.1 (Barn's) at every first prepare, so no Barn behaviour passes them together with the existing sqlite_limit_length_applies_to_the_connection (Barn with a lazily read schema failed that case: 1 failed, 326 passed over K='sqlite or json').

## Next step

None after the commit; Barn's PR carries the fix.
