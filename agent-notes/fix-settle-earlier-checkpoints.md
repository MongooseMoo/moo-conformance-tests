# fix/settle-earlier-checkpoints (PR #322)

## Goal
A checkpoint restart step must adopt only a checkpoint requested by its own test, never a late
checkpoint from an earlier test on the same managed server. Barn CI run 46880188637 lost
`empty_fork_checkpoint_restart` (E_PROPNF) when it ran after `dump_database.yaml`.

## State
- The runner (`_snapshot_log_offset`, for tests with a `restart_server.checkpoint_timeout_ms` step)
  does a `return 0;` round trip, then calls `ManagedServer.settle_checkpoint_output()`. That polls
  the current process's log until `checkpoint_log_pending()` returns None: every checkpoint start has
  its end, no request comes after the last start, and ToastStunt's finished temporary file has been
  renamed. The file boundary is taken after that.
- Log forms come from the sources. Barn: `server/server.go` ("checkpoint started", "checkpoint complete",
  "checkpoint failed") and `builtins/system.go` ("CHECKPOINTING: dump_database() requested").
  ToastStunt: `db_file.cc` dump_database ("CHECKPOINTING on <temp> ...", "... finished" then rename,
  "Abandoning checkpoint attempt"), `server.cc` main loop (signal request line; a request's start is
  logged in the same pass as the requesting task), and `log.cc` (fflush after each line).

## Decisions and why
- The first commit settled on a 250 ms quiet window. That was rejected: a timing window cannot tell
  a slow earlier checkpoint from a finished one. The server log gives a deterministic signal instead.

## Verification (2026-12-03/04)
- `tests/test_checkpoint_restart.py::test_restart_ignores_checkpoint_an_earlier_test_requested`
  publishes the earlier checkpoint 1 s late, with no staging file in the meantime. It fails on main
  and on the quiet-window commit, and passes here.
- `pytest tests` gives 702 passed and 9 skipped. `ruff check .` is clean.
- Managed runs of `_tests/server/dump_database.yaml` then `_tests/server/empty_fork_checkpoint_restart.yaml`
  with the log-based settle, rerun at 02:21 UTC: a Barn build sleeping 400 ms between checkpoint
  capture and serialization had 7 passed in 3 of 3 runs, and the WSL Toast oracle had 7 passed in
  3 of 3 runs. The same Barn build on main's harness failed 3 of 3 with E_PROPNF.

## Surprises
- The first PR runs (47247110755, 47247108765) ended in startup_failure, and so did the 23d52b3 runs
  (47250949864, 47250948138). The cause was not the incident. The run annotation said: "GitHub restricts
  `pull_request_target` on public repositories by default. To allow the event trigger, configure an
  Actions policy." GitHub has enforced that default since 2026-12-02 for public repos with no Actions
  event policy. Q chose to allow the event: repository Actions policy 22398 (active) allows
  pull_request_target and push for exactly toast-conformance.yml and trusted-head-check-probe.yml.

## Next step
Once this merges, bump Barn's `.github/conformance-suite.sha` in a separate Barn PR.
