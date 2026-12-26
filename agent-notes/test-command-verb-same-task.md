# A row for the task a command verb runs in

Plan: "don't forget the conformance tests" (Q, while Toast differences found in Mongoose's in-game tests were being fixed in Barn)

## Goal

Toast runs a listener's `do_command` and the command verb after it as one task (`tasks.cc`
`do_command_task`). `server/command_verb_task` pins it: the same `task_id()`, `task_local()` carried
over, and a new task for the next line.

## State

- [x] The row passes on Toast. `moo-conformance -k "capability_admission or command_verb_task"` with the managed Toast command of CLAUDE.md. Done when: all pass. | Evidence: 2 passed.
- [x] It passes on Barn with the fix and fails without it. The same selection with Barn's managed command. Done when: both seen. | Evidence: 2 passed with the fix; without it the row gives [1, 0, 0] for [1, 1, 1].
- [ ] The change is merged. `gh pr view --repo MongooseMoo/moo-conformance-tests test/command-verb-same-task --json state` Done when: MERGED.
