# Rows for what the Mongoose switch found

Plan: "don't forget the conformance tests" (Q, while Toast differences found in Mongoose's in-game tests were being fixed in Barn)

## Goal

Every difference from Toast that was fixed in Barn for the switch, and that MOO code can see, has a
row here that passes on Toast.

| Barn change | Row |
|---|---|
| `eval()` runs with its caller's player | `builtins/eval_player` |
| a value set back after `chparents()` no longer loses the commit | `objects/reparented_then_restored_value` |
| `queued_tasks()` lists no finished task | `builtins/queued_tasks_finishing` |
| a WAIF field first read after an irreversible call is current | `language/waif_fields_changed_by_other_tasks` |
| `ATTACH` past the limit, and by absolute path | `builtins/sqlite_attach` |

Not here: tasks saved inside `create()`, `recreate()` or `recycle()`. The Toast this suite pins
cannot resume them; Barn's cross-engine checkpoint job covers them. The 64-bit SQLite binding is
an option for Mongoose's fork; `sqlite_execute_int_bind` holds the stock behavior.

## State

- [x] The rows pass on Toast. `moo-conformance -k "capability_admission or eval_player or reparented_then_restored or queued_tasks_finishing or waif_fields_changed or sqlite_attach"` with the managed Toast command of CLAUDE.md. Done when: all pass. | Evidence: 8 passed.
- [x] They pass on Barn with the fixes. The same selection with Barn's managed command. Done when: all pass. | Evidence: 8 passed. On Barn from before the fixes 4 rows fail: the changed player, both `ATTACH` rows and the reparented value. The `queued_tasks()` and WAIF rows pass there too, so they are coverage and do not reproduce those two faults.
- [ ] The change is merged. `gh pr view --repo MongooseMoo/moo-conformance-tests test/mongoose-switch-findings --json state` Done when: MERGED.
