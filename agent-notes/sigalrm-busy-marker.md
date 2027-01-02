# Mark the busy SIGALRM task with a file

## Goal

`sigalrm_during_running_task_requests_checkpoint_without_aborting_task` fails on Barn since #395,
which I wrote and ran only on ToastStunt. Make it pass on both.

Plan: "Q's order for the work covers every fix it turns up"

- [x] Reproduce on Barn master: `bash scripts/run-packaged-conformance.sh ctx _tests/server/signals_timers.yaml`. Done when the test fails. Evidence: 1 failed, 10 passed.
- [x] Have the task write a file in place of a log line: `git diff origin/main`. Done when the test waits for that file. Evidence: it waits for `files/alarm_busy.started`.
- [x] Run it on both servers: `moo-conformance _tests/server/signals_timers.yaml`. Done when both pass. Evidence: both passed.
- [x] Run every file #395 changed on Barn master: `bash scripts/run-packaged-conformance.sh ctx <files>`. Done when all pass. Evidence: all passed; the one case that needs a non-root user was skipped.
- [x] Commit: `git commit`. Done when `git status` is clean. Evidence: this note is in the commit.
- [ ] Pull request: `gh pr create`. Done when its checks are green and it is merged.

## State

See the plan.

## Decisions and why

- Barn holds server_log() text until the task commits (builtins/system.go, publishOnCommit). The
  task now runs until the test writes a file, so its first log line never appeared.
- Before #395 the test passed on Barn because the log line appeared when the 3 second loop had
  ended, so the signal arrived after the task and not during it.

## Surprises

- Running the suite through a symlinked folder makes suite teardown run after the first test, and
  the rest of that file fails with E_PROPNF. Use a real copy of the suite.

## Next step

The first open item in the plan.
