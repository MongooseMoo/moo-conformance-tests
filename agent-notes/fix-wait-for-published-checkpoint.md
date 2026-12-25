# Wait for the published checkpoint before a restart

## Goal

Stop six restarts in four server tests from racing the checkpoint they requested. Barn's merge queue dropped PR 2602 on 2026-12-25 because `repeated_name_resolves_to_first_slot_across_checkpoints` read the value from before the checkpoint.

Plan: "let's trace down the goodput failure"

- [x] Replace each `wait: 1500` plus `restart_server.wait_ms: 300` after `dump_database()`: `git diff origin/main --stat`. Done when six places in four files use `checkpoint_timeout_ms: 10000`. | Evidence: six replacements, four files.
- [x] Run the four files on ToastStunt: `uv run --frozen moo-conformance --server-command=... -k "<the four names>"`. Done when all pass. | Evidence: 10 passed, none skipped.
- [x] Run the four files on Barn: the same command with Barn's server command. Done when all pass. | Evidence: 10 passed, none skipped.
- [ ] Open the pull request: `gh pr create --repo MongooseMoo/moo-conformance-tests`. Done when its checks are green.

## Decisions and why

- `checkpoint_timeout_ms` exists for this: `docs/YAML_SCHEMA.md` says to use it instead of a fixed sleep. It waits for a finished checkpoint file and fails at the deadline instead of loading the old database.

- The `last_move` test is skipped unless the run names a profile: `--profile toaststunt`, or Barn's `--oracle-profile-manifest`. Name the four files as arguments: `-k` alone collects the whole suite and needs admission evidence.

## Next step

Merge the pull request once its checks are green.
