# Run each suite's teardown

Plan: "Make it so!"

- [x] Run the teardown after a suite's last test: `uv run --frozen pytest tests/test_suite_teardown.py`; Done when the unit tests pass | Evidence: 4 new tests pass
- [x] Prove it on the whole suite: `gh pr checks`; Done when CI is green and the Toast runs that use this harness have no failure | Evidence: CI green; 14,947, 14,978 and 15,008 passed with this harness, none failed

## Goal

A suite's `teardown` runs after its last test, as the user it names. Nothing in a real run called `run_suite_teardown`, so the server options that `server/limits.yaml` sets stayed set for every suite after it, and 18 correct tests in pull request #366 failed on CI because of that.

## State

`pytest_runtest_teardown` in `plugin.py` calls it for the suite that `run_suite_setup` last started, when the next item belongs to another suite or there is none. `tests/test_suite_teardown.py` covers it. Pull request #367 is open and its checks pass. #366 does not depend on it: its `yin` tests were made independent of the tick limit.

## Decisions and why

- It is skipped when every test of the suite was skipped, when its setup never ran, or when a restart gave the server a fresh database: there is nothing to undo.
- Setup runs again if a suite comes back later in the run, because providers are ordered before consumers.
- Errors in a teardown are still ignored, as they are in setup.

## Next step

Merge when Q orders it.
