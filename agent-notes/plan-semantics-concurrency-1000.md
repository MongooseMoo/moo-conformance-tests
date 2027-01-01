# A thousand more useful tests: language semantics and concurrency

Plan: "How can we get at least a thousand more useful tests that test things that we don't currently test, especially around the semantics of the language and the concurrency model?"

- [x] Measure what the suite never runs in Toast: `run_cov.py` over all 751 files on a gcov build of 03af4fa; Done when every shard finishes and gcov reports per function | Evidence: 14,982 passed, 2 skipped, 0 failed
- [x] Merge PR #345: `gh pr merge 345 --merge --auto`; Done when mergedAt is set | Evidence: merged 2026-12-24 06:34 UTC
- [x] Merge PR #341: `gh pr merge 341 --merge --auto`; Done when mergedAt is set | Evidence: merged 2026-12-24 06:50 UTC, all three Toast suites passed
- [x] Publish this plan: `gh pr create`; Done when the PR is open | Evidence: PR #362
- [x] Give Q the plan: final message; Done when Q has the answer to the question | Evidence: given in the session that opened PR #362

## Goal

Answer Q's question above. The deliverable is a plan backed by measurements. No tests are written until Q orders it.

## State

### What was measured

- Suite at a24a248: 6,457 written tests, 15,005 after table expansion. 10,616 are in `builtins/`, 1,997 in `language/`, 442 in `server/`, 29 in `fork/`.
- Whole suite on Toast 03af4fa with gcov, `--profile toaststunt`: about two and a half minutes in 12 shards.
- Lines and branches never executed:

| File | Lines missed | Branches missed |
|---|---:|---:|
| tasks.cc (scheduler) | 173 of 1,533 | 320 of 1,463 |
| execute.cc (VM) | 161 of 2,292 | 984 of 3,690 |
| background.cc (threaded builtins) | 45 of 172 | 39 of 112 |
| code_gen.cc | 27 of 856 | 22 of 333 |

Branch counts include defensive and impossible branches, so they are not a count of missing tests. Counters are lost when a process panics or leaves by `_exit`.

### What has no test

- `queued_task_limit`: E_QUOTA from `fork`, `suspend()` and `read()` (tasks.cc 1251-1254, 1265, 1320). The name appears in no test.
- Loops over an object range, `for x in [#1..#5]` (execute.cc 1055-1060).
- A suspend, a kill, or an error value in a non-debug frame, returned through a builtin that had called a verb (execute.cc 341-357, 366-370).
- `kill_task()` on a reading task whose queue is active (tasks.cc 2725-2732), and E_PERM from killing another programmer's exec task (2765-2766).
- `break` or `continue` leaving a `try ... finally`. A scan found no `break` or `continue` lexically inside a `try` body or `finally`. The three files that hold both words use them apart.

### Proposed families

Counts are estimates of distinct cases before the filter below.

| Family | What varies | Cases |
|---|---|---:|
| Leaving a block | fall through, return, break, named break, continue, caught raise, uncaught raise, out of ticks, self-kill; through `finally`, `except`, nested blocks, each loop kind and a verb call; with and without a suspend on the way | 230 |
| Builtins that call verbs | move, create, recreate, recycle, eval, call_function, pass; the verb returns, raises, suspends, suspends then raises, kills itself, runs out of ticks; debug and non-debug frames | 140 |
| Task schedules | two and three tasks using fork, suspend(0), timed and indefinite suspend, resume, read, yin; same and different programmers; asserted by order of events | 300 |
| Task control by state | kill_task, resume, task_stack, queued_tasks, queue_info against each task state; as owner, wizard and another programmer | 110 |
| Task limits | queued_task_limit from the player property and the server option, at, below and over the limit, with each way of queueing | 40 |
| World changed during a suspend | verb recoded or deleted, object recycled or renumbered, parent changed, wizard bit cleared, property removed; seen from the suspended frame, its caller, a pending fork and a pending read; live and after a restart | 120 |
| Evaluation order | which operand runs first and what survives an error or suspend halfway, for every multi-operand form not already in the scatter and nested-write suites | 150 |
| Uncovered language lines | object ranges, integer and object range ends, WAIF and property error paths | 40 |
| Several connections | held input, out-of-band input, disconnect or reconnect during read, forced input against typed input, fairness between programmers | 100 |

Total: 1,230.

## Decisions and why

- A candidate stays only if it does at least one of: runs a Toast branch nothing else runs, catches a fault seeded into Toast or Barn that the current suite misses, or shows a difference in another engine. Otherwise it is dropped. Line coverage alone cannot judge combinations of features, which is why seeded faults are needed.
- Expected values are worked out from Toast's source first and then checked on Toast. Each case runs repeatedly under load, and an unstable one is dropped.
- Schedules assert the order of events, with no assertion on elapsed time. Where Toast's order comes from its usage accounting in whole seconds, the case asserts only what Toast guarantees.
- PR #82 already added 1,122 value-matrix rows (equality, relational, membership, string offsets), so this plan targets behaviour.
- Families land as separate data PRs, because CI refuses a PR that mixes harness code and test data.
- Start with leaving a block and task limits: both are small, untested areas with source already read, and they prove the filter before the larger families.

## Surprises

- `.venv` in the main checkout is an empty shell dated 7 November. Windows `uv` must use `UV_PROJECT_ENVIRONMENT=.venv-win`.
- Without `--profile toaststunt`, 3,302 tests skip for features Toast has.
- Stack protection hides or shows Toast bugs: PR #341 passed on the Debian build and aborted on CI's Ubuntu build. Checking new cases should use a build with `-fstack-protector-strong`.

## Next step

Q's order to write the tests. Then build the seeded-fault filter and the first two families.
