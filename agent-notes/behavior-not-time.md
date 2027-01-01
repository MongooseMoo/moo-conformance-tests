# Test behavior, not time (YAML suites)

## Goal

Q: "Please fix any tests which wait / use time rather than testing behavior? worktree please."

Done means: every YAML test that waits on, or measures, time where it should check
behavior is fixed in this worktree and committed. Push, PR and merge are not included.
The Python tests are on branch `behavior-not-time-python`, because
`.github` change_boundary rejects a PR that mixes test data with controller code.

Plan: "Please fix any tests which wait / use time rather than testing behavior? worktree please."

- [x] Edit the suites: `git diff origin/main --stat`. Done when no fixed `wait:` stands in for an event. Evidence: one `wait:` is left, in signals_timers.yaml (reason below).
- [x] Run every changed file on ToastStunt: `uv run --frozen moo-conformance <changed files> --profile toaststunt`. Done when all pass. Evidence: nine shards passed; the 16 cases skipped for lack of the queued_tasks provider passed in a second run with it.
- [x] Run the case that root skips: `moo-conformance _tests/server/database_disk_size_failed_dump.yaml` as user nobody. Done when it passes. Evidence: 4 passed, after it exposed a quoting error in the new step, now fixed.
- [x] Duplicate lint: `moo-lint-duplicates --baseline ci/duplicate-baseline.json`. Done when it passes. Evidence: baseline matched exactly.
- [x] Commit: `git commit`. Done when `git status` shows no change of this task left. Evidence: this note is in the commit.
- [x] Rebase: `git rebase origin/main`. Done when it finishes, and tests that came with main are searched for waits. Evidence: rebased; two `wait: 300` steps in checkpoint_pending_finalization.yaml are fixed too.
- [x] Final run on the rebased tree: `uv run --frozen moo-conformance <changed files> --profile toaststunt`. Done when all pass. Evidence: 52 of the 53 changed files passed, and the case root skips passed as nobody. The local profile deselects toastcore_interactive_lifecycle.yaml, so CI was the first to run it, and it failed. Its fix passed in a copy whose profile sets toastcore_fixture to true.

## State

See the plan. Pull request #395 holds this branch and #396 the Python tests. Q ordered both merged when green.

## Decisions and why

- Login, hook and fork events: poll for the event (`poll_ms`), then check.
- "Did not happen" and "only once": make every ready task run with `suspend(0)`, then check.
  ToastStunt's main loop handles signals, checkpoints, recycling, network input and ready
  tasks on each pass.
- Input that must be ignored or held: send a later line and wait for its effect.
- Tasks held over a restart: `suspend()` and `resume(task)` in place of `suspend(6)`.
- Connect timeout: compares the order in which two connections time out, not a measured delay.
- Stacked diamonds: 64 levels, so a walk over every path never finishes, in place of a ratio of two clock readings.
- SIGALRM during a busy task: the task runs until the test writes a file, in place of a 3 second loop.

Kept, because time is the behavior:

- `down_ms` restarts: a task's deadline passes while the server is down.
- Delayed forks over a restart: `resume()` cannot reach a delayed fork.
- connect and login timeouts, lag thresholds, seconds limits, `seconds_left`, `ftime` and `time`.
- `resume_reaches_task_whose_suspension_expired_unrun`: the expired deadline is the case tested.
- signals_timers.yaml `wait: 1000`: lets an outbound connect block inside the server. Nothing the
  test can read shows that the server is blocked.

## Surprises

- `suspend(0)` does not wait for ready tasks of another programmer. `fork_task_runs_with_forking_permissions`
  loops on `suspend(0)` until the fork has logged.
- A trusted address's blank first line never reaches do_login_command, so the PROXY line makes the only call.
- In an unquoted YAML value, ` #0` starts a comment and silently shortens the code.
- On toastcore.db, an eval that calls `suspend()` gets no reply the harness recognizes, so the step
  times out. Use a separate step, which already runs on a later pass of the main loop.
- The toaststunt profile sets `toastcore_fixture: false`, so a local run deselects the ToastCore
  suite. Read the deselected count before calling a file passed.
- Running as root skips tests that need `unprivileged_posix`.

- Seven cases fail on the local ToastStunt build with and without this branch, in files it does
  not change: two in divergence_utility_builtins, one in distance_endpoint_dimensions, two in
  sqlite_execute_int_bind and two in generated_builtins/frandom.

## Next step

Merge #395 and #396 once their checks are green.
