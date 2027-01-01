# Strict typing and cleanup of the Python harness

- [ ] `mypy --strict` passes on `src/moo_conformance`, `tools` and `bench`, and CI enforces it
- [ ] The step parser, step executor, capability caches and result checks are split into small typed units
- [ ] New unit tests cover the extracted units
- [ ] Pull request is open with green CI

## Goal

Q: "get the actual Python code cleaned up with strong typing and good tests? pr your work. worktree please."

## State

In progress on `refactor/typed-python`, worktree `C:/Users/Q/code/moo-conformance-typed`.

## Decisions and why

- YAML suites, databases and profiles are not touched: CI rejects a pull request that mixes harness and suite data.
- Formatting is its own commit so the later commits show only real changes.
- `tests/` is not reformatted, because open pull request 392 edits it.

## Next step

Finish the refactor, then open the pull request.
