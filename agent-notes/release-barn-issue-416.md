# Barn issue 416: reserved fixture ports

Plan: "Job: fix MongooseMoo/barn issue #416 (\"builtins: destination policy for outbound requests (curl can reach loopback and the debug endpoint)\") before Barn's v1.0.0 release." (team-lead brief)

- [x] Port the harness change onto origin/main: `git cherry-pick -n 8df660f`. Done when `uv run --frozen python -m pytest tests/test_managed_server.py -q` passes (71 passed, 3 skipped).
- [x] Commit the suite change: `git commit` on release/barn-issue-416. Done when `git log --oneline -1` shows it. | Evidence: commit "Reserve managed fixture ports before server start" on release/barn-issue-416; the pre-commit duplicate lint and profile guard passed.
- [x] Barn: port #2102 and add the E_PERM refusal, then `go test ./config ./builtins ./server`. Done when those packages pass. | Evidence: Barn branch release/issue-416 (C:/Users/Q/barn-work/rel-416) passes them; a managed run with this branch gave Barn and stock Toast 8 passed, 4 skipped on admission plus the three outbound-connection files.

## Goal

Let a managed Barn run allow outbound connections to exactly the loopback
listeners the suite owns (MongooseMoo/barn#416), without a blanket loopback
exception in the Barn profile.

## State

Ported from the unpublished local branch sol-dec11-416-current-integration
onto current origin/main. An `allocate_port` step with
`reserve_before_start: true` gets a port the managed server holds bound from
before launch; `{fixture_ports}` in the server command expands to those ports
(empty when none). The two network_matrix.yaml secondary-listener cases are
marked. Paired-candidate CI uses Barn's `scripts/managed-conformance-barn.sh`
when the candidate carries it.

`tests/test_managed_server.py` on Windows: 71 passed, 3 skipped.

## Decisions and why

- Ports are reserved before start, because Barn reads its allow-list once at
  startup and the test listener ports were chosen after it.
- Toast commands ignore `{fixture_ports}` (str.format drops unused keys).

## Next step

Merge this before the Barn PR for #416, which moves Barn's suite pin to it.

## Split (team lead, 2026-12-18)

The suite's change_boundary.py rejects a PR that changes harness code and test data together. PR #350 keeps the harness (fixture-port reservation and {fixture_ports}); the network_matrix.yaml rows that use it are on branch release/barn-issue-416-data, to open after #350 lands.
