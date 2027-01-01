# Strict typing and cleanup of the Python harness

Plan: "This is kinda sloppy, get the actual Python code cleaned up with strong typing and good tests? pr your work. worktree please."

- [x] Split the step parser, step executor, capability caches and result checks into typed units. Check: `mypy`. Done when it reports no errors with `strict = true` in `pyproject.toml` | Evidence: "Success: no issues found in 46 source files"; the nine test files changed with the code pass
- [ ] Compare the old and new code on the same inputs: every bundled suite, and generated literals, expectations and database dumps. Check: `git archive origin/main` beside the worktree, same script against both. Done when every difference is explained or fixed
- [ ] Write unit tests for the extracted modules. Check: `pytest tests/test_moo_literals.py tests/test_expectations.py tests/test_database_dump.py`. Done when they pass
- [ ] Make CI type-check the tools and benchmarks too. Check: `mypy src/moo_conformance tools bench` in the workflows. Done when the workflow tests pass
- [ ] Open the pull request. Check: `gh pr checks --watch`. Done when every check is green

## Goal

Q: "get the actual Python code cleaned up with strong typing and good tests? pr your work. worktree please."

Merging is not ordered.

## State

In progress on `refactor/typed-python`, worktree `C:/Users/Q/code/moo-conformance-typed`.

## Decisions and why

- YAML suites, databases and profiles are not touched: CI rejects a pull request that mixes harness and suite data.
- Formatting is its own commit so the later commits show only real changes.
- `tests/` is not reformatted, because open pull request 392 edits it.
- `SocketTransport._send`, `_receive`, `_login` and `_parse_response` keep their names and contracts: Barn's `scripts/jepsen_checkpoint.py` overrides the first two.
- `mypy` checks against Python 3.10, the oldest version the package declares. That found `ExitStack.enter_context` and `datetime.UTC`, which need 3.11.

## Surprises

- `semantic_edges_generator --check` cannot pass on main: its four output suites are not in the tree. They are data, so this pull request cannot add them.
