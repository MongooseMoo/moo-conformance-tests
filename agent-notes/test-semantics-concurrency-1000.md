# A thousand semantics and concurrency tests

Plan: "Make it so!"

- [x] Build the filter: Toast copies with seeded faults; Done when each fault builds and the unmodified copy passes the new files | Evidence: 13 faults plus 64-bit and 32-bit stock Toast built; both stock builds pass both new files
- [x] Leaving a block and task limits: `moo_conformance --moo-suite-path` on the new files; Done when they pass on Toast and are filtered | Evidence: both files pass on 64-bit and 32-bit Toast; 114 of 308 and 69 of 81 kept, plus 220 limit sequences
- [x] Task control by state, builtins that call verbs, uncovered language code: `moo_conformance --moo-suite-path` on the new files; Done when they pass on Toast and are filtered | Evidence: all pass on both Toasts; 60 of 189, 59 of 292 and 20 of 46 kept
- [x] Task schedules, changes during a suspend, evaluation order, several connections: `moo_conformance --moo-suite-path` on the new files; Done when they pass on Toast and are filtered | Evidence: all pass on both Toasts; 142 of 200, 12 of 78, 0 of 269 and 413 of 450 kept
- [x] Final proof: the whole suite on 64-bit and 32-bit Toast and on Barn; Done when Toast has no failure, Barn differences are listed, and at least 1,000 new tests are kept | Evidence: 0 failures on both Toasts, 188 Barn differences listed below, 1,109 new tests kept, 60 repeats under load clean

## Goal

Q's order, "Make it so!", covers the plan in `plan-semantics-concurrency-1000.md` (PR #362): nine families, filtered, at least a thousand kept.

## State

Branch `test/semantics-concurrency-1000` from origin/main. 2,133 cases were written in ten families of files; 1,109 are kept in nine files and the rest removed:

- `vm/leaving_blocks.yaml` 114 of 308
- `server/queued_task_limits.yaml` 69 of 81
- `vm/callback_endings.yaml` 59 of 292
- `server/task_control.yaml` 60 of 189
- `server/task_schedules.yaml` 142 of 200
- `server/world_changed_while_suspended.yaml` 12 of 78
- `server/connection_input_queue.yaml` 413 of 450
- `language/loop_and_waif_edges.yaml` 20 of 46
- `server/task_limit_sequences.yaml` 220 of 220
- `language/operand_order.yaml` 0 of 269, file removed: every fault it catches is caught already, and Barn passes it all

Final proof is done: the whole suite has 0 failures on 64-bit Toast (16,087 tests) and 32-bit Toast (16,031), and 188 on Barn, all in the new files. The nine new files then ran 60 times under heavy load on 64-bit Toast with no failure. `input_queue_382` was removed after that proof.

## Decisions and why

- Expected values come from a Python model of the rules in Toast's source, and Toast then checks them. Values are never copied from a Toast run.
- The YAML is the durable product. CI refuses a PR mixing harness code with test data, so no generator is added.
- A case is kept when it goes red under a planted fault that leaves the existing 14,977 tests green, or when Barn differs from Toast on it. 1,084 are kept for the first reason, 25 only for the second.
- 63 planted faults. Reds that come only from how a file waits for its tasks do not count: `leaving_blocks` and `callback_endings` poll `queued_tasks()`, so three faults are left out for them.
- The sequence tests reuse two programmers, so a leaked count could give false credit; all 220 also go red under faults that cannot leak.
- Fairness between programmers is not tested: Toast orders queues by whole seconds of use.

## Barn differences from Toast

- `callback_endings` 38: an error, tick exhaustion or kill in `:recycle` leaves the object in place, Toast destroys it; in `:accept` it stops a wizard's move, Toast makes the move.
- `queued_task_limits` 18: `yin()` ignores the queued-task limit; `fork` and `suspend()` agree with Toast.
- `task_control` 8 and `task_schedules` 14: `queued_tasks()` keeps the old far-future start time after `resume()`, which also changes the listing order.
- `connection_input_queue`: lines already queued when `hold-input` or `disable-oob` changes. Lines queued just before the hold still run; `read()` can return a later line first; waiting out-of-band lines are not always run. Barn's code has not been read for the cause.
- `loop_and_waif_edges` 1: a WAIF property deleted from its class and added again keeps the old value; Toast gives the new default.
- `leaving_blocks` 1: an uncaught error whose finally then kills the task is not reported.

## Next step

The pull request is open; merge it when Q orders that.

## Surprises

- The first CI run on the pull request failed 18 `yin` cases in `queued_task_limits`. CI runs the whole suite on one server; `server/limits.yaml` runs earlier and sets `$server_options.fg_ticks` to 2147483647, so `yin(0, 59999)` had ticks to spare and did not yield. The earlier proof split the suite over many servers and missed it. The cases now ask for one tick more than the task has left.

- First final proof: 0 failures on both Toasts (16,087 and 16,031 tests), 252 on Barn, all in the new files. Repeats under load failed twice, both from one port clash: a connection test in one run opened port 62527 while another run's server was restarting on it, and received that run's commands. `connection_input_queue` opened a port per case; it now opens one for the whole file. The repeated proof is clean.
- Barn is not steady on `connection_input_queue`: over four runs 105 cases always differ from Toast and 67 more only sometimes. A case whose only reason was a difference seen in one run of four (`input_queue_382`) was dropped.
- `read()` does not check `queued_task_limit`; only fork, suspend, yin and threaded builtins do.
- The pending uncaught-error or timeout report belongs to one run of the VM (`run_interpreter` clears it). A finally that suspends while an uncaught error passes through loses the report; a finally that kills the task still reports the original error.
