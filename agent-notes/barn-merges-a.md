# Barn merges batch a: conformance coverage

Goal: classify Barn PRs 1600 1609 1616 1620 1621 1633 1638 1645 1648 1649 1652 1669 1670 1671 1672 1673 1674 1675 1678 1679 1682 1683 and add Toast-verified YAML cases for the catchable ones that have no coverage yet. Branch test/barn-merges-a. Nothing is pushed.

| PR | Title | Class | Reason | Coverage | Toast result |
|---|---|---|---|---|---|
| 1600 | Reject anonymous objects saved twice under one id | NOT CATCHABLE | Barn refused to load such a file both before the fix (store construction error) and after it (reader error). Only the error changed. | none needed | n/a |
| 1609 | Keep recycled object IDs consistent after reset | CATCHABLE | db/store/store_lifecycle.go:367 `LowestFreeID` took a recycled ID without checking that the slot was still free, and db/store/store_metrics.go:193 `ResetMaxObject` kept recycled IDs above the new maximum. After recycle(top), reset_max_object() and a create() that reuses top's number, renumber() of a later object chose that live number. | new: builtins/recycled_slot_visibility.yaml::renumber_after_reset_skips_the_number_create_reused | PASSED in 3 runs |
| 1616 | Validate compiler IR once with a typed child walk | NOT CATCHABLE | Compile speed. Diagnostics and positions stay the same. | n/a | n/a |
| 1620 | Reduce store lock contention during WAIF maintenance | NOT CATCHABLE | Lock contention | n/a | n/a |
| 1621 | Preserve typed callers in suspended VM checkpoints | CATCHABLE | The live and popped-frame root visitors (vm/value_roots.go), the checkpoint walk (task/snapshot.go:291) and the frame writer (db/format/writer_vm.go:348) all skipped `frame.CallerValue`. An anonymous object whose only reference was a forked frame's caller (when the fork body never reads `caller`) was not kept alive, and a checkpoint saved it as a numbered stand-in. Toast copies the whole runtime environment, SLOT_CALLER included, into the fork. | new: language/anonymous.yaml::anonymous_caller_held_only_by_a_suspended_fork_stays_alive; server/fork_anonymous_caller_checkpoint_restart.yaml::anonymous_caller_of_suspended_fork_survives_checkpoint_restart | PASSED in 2 runs with --profile toaststunt; SKIPPED under the lead's command (see Surprises) |
| 1633 | Avoid redundant WAIF property work and containment allocation | NOT CATCHABLE | Allocation and speed | n/a | n/a |
| 1638 | Publish direct reference index updates as a batch | NOT CATCHABLE | A GC scan running between two index writes of one commit could miss a moved anonymous reference. A MOO program cannot schedule that interleaving. | n/a | n/a |
| 1645 | Run outbound-disabled MOO conformance in CI | CATCHABLE | Adds Barn's `--log-file` named log with SIGUSR1 reopen (logging/named_file.go, server/signals.go). Before this, Barn lacked named_log_file and those rows skipped. | existing: server/signals_log_rotation.yaml::usr1_{label}_reopens_rotated_log, ::usr1_{label}_hook_keeps_rotated_descriptor_open; server/signals_user_hooks.yaml::hook_{signal}_{label}_suppresses_default; outbound-off rows in builtins/network_matrix.yaml and open_network_connection_options.yaml | not rerun (no new cases) |
| 1648 | Restrict curl outbound socket destinations by default | NOT CATCHABLE | Barn-only security policy. Before it, Barn's curl had no destination filter, the same as Toast's, so a conformance test would have passed. | n/a | n/a |
| 1649 | Warn when a threaded completion leaves a task suspended | NOT CATCHABLE | Barn log warning only | n/a | n/a |
| 1652 | Read live debug gauges from the listener owner | NOT CATCHABLE | Barn /debug/vars diagnostics | n/a | n/a |
| 1669 | Support native telnet over WebSocket | NOT CATCHABLE | Barn-only listener option. Toast has no WebSocket listener. | n/a | n/a |
| 1670 | Give each setup-java run its own toolchains.xml | NOT CATCHABLE | CI | n/a | n/a |
| 1671 | Accept a fuzz parallelism of 1 | NOT CATCHABLE | Fuzz script | n/a | n/a |
| 1672 | Wait for the reader to hold the gate in the history floor test | NOT CATCHABLE | Go test fixture | n/a | n/a |
| 1673 | Pin the conformance suite with the checkpoint settle fix | NOT CATCHABLE | Suite pin | n/a | n/a |
| 1674 | Set the pipe deadline before the max-duration timer starts | NOT CATCHABLE | moo_client test | n/a | n/a |
| 1675 | Keep the dispatch slot across yin() commit yields | NOT CATCHABLE | A player's command keeps its scheduler slot at Barn's internal commit-only yin() yield. The Go regression needs a single worker and an unrelated task becoming due mid-command. With Barn's normal worker pool, other tasks still interleave. | n/a | n/a |
| 1678 | Pin the Mongoose fixture to the 2026-12-05 checkpoint | NOT CATCHABLE | CI fixture pin | n/a | n/a |
| 1679 | Write a call after a returning except handler in Toast's form | NOT CATCHABLE | Changes which frame encoding Barn writes into its own checkpoint. Barn resumed either form; only Toast reading a Barn-written file sees the difference. | n/a | n/a |
| 1682 | Run a command's fork beside its siblings | NOT CATCHABLE | Dispatch lanes (concurrency) for sibling forks' first runs. A fork still runs before the slice that forked it resumes. | n/a | n/a |
| 1683 | Load protect flags at every startup | NOT CATCHABLE | The server already loaded protect flags at startup (server/server.go). The fix moves the call so `barn eval` and offline-checkpoint get the flags too. Barn CLI tools only. | n/a | n/a |

## Surprises

- The `anonymous` feature on this Toast build: the lead's exact command decides `anonymous` from `server_version("features")` (src/moo_conformance/test_conformance.py:148-225). That list does not include it on /root/src/toaststunt/build-release/moo, so every anonymous test skips, including the existing anonymous_lost_reference_calls_recycle. Under that command both 1621 cases are SKIPPED, which does not count as verified. Adding `--profile toaststunt` (profiles/toaststunt.yaml:19, `anonymous: true`) runs them, and they passed on Toast twice. Barn CI needs that profile, or a features list that names anonymous, for them to run.
- 1648: since this PR, Barn's default curl() refuses loopback, private, link-local, unspecified and multicast destinations, and requests that go through an environment HTTP proxy. Toast's curl() does neither. No conformance case uses a loopback HTTP endpoint (builtins/url_curl.yaml uses example.com), so nothing fails today. A Toast-asserted curl-to-loopback case would fail on Barn by design.
- 1600: Toast's ng_read_object (db_file.cc) would accept a file with two anonymous records saved under one id and overwrite the first object (as described in the Barn PR; not run). Barn now rejects such a file. No case was written: both Barn versions refuse the file, and Toast's own writer never produces one.
- 1675 (not tested): the PR says Toast's yin() returns at once while ticks_remaining is at least 2000 and at least 2 seconds remain. Barn's yin() yields with suspend(0) once a root slice has run 10000 ticks, and a fork(0) the command made still runs first at that yield (the PR keeps that ordering). A command that forks, then runs about 15000 ticks with yin(), could see the fork's writes on Barn but not on Toast. This divergence predates the PR; I did not write or run a case for it.
- No case was dropped for varying between runs.

## Toast runs

1. Lead's exact command, `-k "capability_admission or <3 new names>"`: 2 passed, 2 skipped (anonymous feature).
2. The same command with `--profile toaststunt`, plus anonymous_lost_reference_calls_recycle as a control: 5 passed.
3. The same command with `--profile toaststunt`, all new cases: last summary line below.

Last Toast run of all new cases together:

`=============== 4 passed, 14760 deselected in 431.57s (0:07:11) ================`
