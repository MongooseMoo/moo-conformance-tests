# A thousand more useful tests: language semantics and concurrency

## Goal

Answer Q's question: "How can we get at least a thousand more useful tests that test things that we don't currently test, especially around the semantics of the language and the concurrency model?" The deliverable is a plan backed by measurements. No tests are written until Q orders it.

## State

- Suite size counted on the stale main checkout: 6,284 written tests, 14,786 after table expansion; 10,456 are in `builtins/`, and `create_call_shapes.yaml` plus `verb_code_call_shapes.yaml` hold 5,593.
- A gcov build of CI's pinned Toast (03af4fa) is being made in WSL at `/root/.cache/mct-coverage`, to run the origin/main suite and list unexecuted lines in tasks.cc, execute.cc, background.cc and the compiler.

## Decisions and why

- Line coverage finds untouched code only. Combinations of features need a separate inventory, because covered lines say nothing about pairs of behaviours.
- PR #82 already added 1,122 value-matrix rows (equality, relational, membership, string offsets), so this plan targets behaviour instead.

## Surprises

- `.venv` in the main checkout is an empty shell dated 7 November. Windows `uv` must use `UV_PROJECT_ENVIRONMENT=.venv-win`.
- gcov counters are lost for processes that end in a panic or `_exit` (checkpoint children), so those paths read as uncovered when they may not be.

## Next step

Read the coverage result, inventory feature combinations, and give Q the plan.
