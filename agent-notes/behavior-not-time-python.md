# Test behavior, not time (Python tests)

## Goal

Q: "Please fix any tests which wait / use time rather than testing behavior? worktree please."

The Python half of branch `behavior-not-time`. It is separate because change_boundary rejects
a PR that mixes test data with controller code. Push, PR and merge are not included.

Plan: "Please fix any tests which wait / use time rather than testing behavior? worktree please."

- [x] Rewrite the timed tests: `git diff origin/main --stat`. Done when they wait for events. Evidence: five tests rewritten, and `suspend(1)` is now `suspend(0)` in test_task_cpu_seconds.py.
- [x] Run both test files: `pytest tests/test_transport.py tests/test_managed_server.py`. Done when all pass. Evidence: 87 passed.
- [x] Break the port wait and the log wait on purpose: `pytest tests/test_managed_server.py`. Done when the rewritten tests fail. Evidence: all three failed.
- [x] Break the login marker and the disconnect after a timeout: `pytest tests/test_transport.py`. Done when the rewritten tests fail. Evidence: each mutation failed its test.
- [x] Run test_task_cpu_seconds.py on ToastStunt: `moo-conformance _tests/fork/fork_timing.yaml`. Done when it passes. Evidence: both passed.
- [x] Lint and types: `ruff check .` and `mypy src/moo_conformance`. Done when both are clean. Evidence: both clean after an unused import was removed.
- [x] Commit: `git commit`. Done when `git status` shows no change of this task left. Evidence: this note is in the commit.

## State

See the plan. Nothing is pushed.

## Decisions and why

- The port-release test frees the port when the restart looks again, and checks the order launch, release, launch.
- The log-wait tests write on the second poll, and use a fake clock for the deadline.
- The login test checks that login returned while the server was still sending.
- The late reply is sent after the client has timed out, not after a sleep.
- Kept: tests of the silence window and the read deadline, and the 2.5 second pipe wait against a
  2 second budget. Time is their behavior.

## Surprises

None.

## Next step

Push and PR, when Q orders them.
