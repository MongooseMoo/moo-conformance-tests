# Run the oracle selection tests with Git's bash on Windows

## Goal

Fix 12 cases of `test_oracle_selection_runs_against_the_data_used_by_each_mode` that fail on
Windows. Found while resolving the conflict between #394 and #396; the standing rule in Q's
global instructions covers it.

Plan: "Q's order for the work covers every fix it turns up"

- [x] Use Git's bash on Windows: `git diff origin/main`. Done when no test starts a bare `bash` there. Evidence: both callers use `bash_executable()`.
- [x] Run the file on both systems: `uv run --frozen --extra dev pytest tests/test_paired_candidate_workflow.py`. Done when it passes. Evidence: 49 passed on Windows and on Linux.
- [x] Make the rejection test expect the mode's name: `uv run --frozen --extra dev pytest tests/test_paired_candidate_workflow.py`. Done when it passes. Evidence: 49 passed on Windows.
- [x] Commit: `git commit`. Done when `git status` is clean. Evidence: this note is in the commit.
- [ ] Pull request: `gh pr create`. Done when its checks are green and it is merged.

## State

See the plan.

## Decisions and why

- Windows searches System32 before PATH, so a bare `bash` starts WSL's, which does not inherit
  CHANGE_MODE. The test finds Git's bash from `git --exec-path`.
- The rejection test expects the mode's name, because an empty CHANGE_MODE also passed it.

## Surprises

None.

## Next step

The first open item in the plan.
