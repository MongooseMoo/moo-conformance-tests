# Barn merges batch a: conformance coverage

Goal: classify Barn PRs 1600 1609 1616 1620 1621 1633 1638 1645 1648 1649 1652 1669 1670 1671 1672 1673 1674 1675 1678 1679 1682 1683; add Toast-verified YAML cases for catchable ones without coverage.

## Findings (appended as found)

- 1600 Reject anonymous objects saved twice under one id: NOT CATCHABLE. Before and after the fix Barn refuses to load such a file (before: store construction error, after: reader error); only the error text changed. Toast's ng_read_object would accept and overwrite (corrupt state), noted in Surprises.
- 1616 Validate compiler IR once: NOT CATCHABLE. Compile performance; diagnostics and positions unchanged by design.
- 1609 Keep recycled object IDs consistent after reset: CATCHABLE. db/store/store_lifecycle.go:367 LowestFreeID returned a recycled ID without checking the slot was still free; after recycle(top) + reset_max_object() + create() reuses that number, renumber() of a later object picked the live number. Existing coverage: recycled_slot_visibility.yaml covers reset + create reuse but not renumber afterwards. New case planned in builtins/recycled_slot_visibility.yaml.
- 1621 Preserve typed callers in suspended VM checkpoints: CATCHABLE (anonymous caller GC). vm/value_roots.go frame visitors and task/snapshot.go:291 omitted frame.CallerValue, so an anonymous object held only as a running fork's caller was not a root; Toast keeps it alive (fork copies the whole rt_env incl. SLOT_CALLER) and only calls its :recycle once the fork ends. New case planned in language/anonymous.yaml.
- 1645 Run outbound-disabled MOO conformance in CI: CATCHABLE (adds `--log-file` named log with SIGUSR1 reopen, logging/named_file.go, server/signals.go; before it Barn lacked the named_log_file capability). Existing coverage: server/signals_log_rotation.yaml (usr1_{label}_reopens_rotated_log, usr1_{label}_hook_keeps_rotated_descriptor_open), server/signals_user_hooks.yaml (hook_{signal}_{label}_suppresses_default); outbound-off rows in builtins/network_matrix.yaml, open_network_connection_options.yaml. Nothing new written.
- 1649 Warn when a threaded completion leaves a task suspended: NOT CATCHABLE. Adds a Barn log warning only; task state and results unchanged.
- 1648 Restrict curl outbound destinations: NOT CATCHABLE. Barn-only security policy; before it Barn's curl behaved like Toast's (no destination filter), so a conformance test would have passed before. After it Barn diverges from Toast by default (see Surprises).
- 1675 Keep the dispatch slot across yin() commit yields: NOT CATCHABLE. Scheduler slot retention for a player's command at Barn's internal commit-only yin() yield; the regression needs one worker and a third-party task becoming due mid-command, which no MOO program controls; with Barn's normal worker pool other tasks still interleave.
- 1679 Write a call after a returning except handler in Toast's form: NOT CATCHABLE. Changes which frame encoding Barn writes into its own checkpoint (compiler/native_layout_emit.go); Barn resumed either form, only Toast loading a Barn-written file sees it.
- 1682 Run a command's fork beside its siblings: NOT CATCHABLE. Dispatch lane (concurrency) for first runs of sibling forks; per-task order relative to the forking command is unchanged.
- 1683 Load protect flags at every startup: NOT CATCHABLE. The server already loaded protect flags at startup (server/server.go); the fix moves that into LoadServerOptionsFromStore so `barn eval`/offline-checkpoint tools get it too. Barn CLI tools only.
- 1620, 1633: NOT CATCHABLE (lock contention / allocation performance).
- 1638 Publish direct reference index updates as a batch: NOT CATCHABLE. A GC reachability scan racing one commit's holder updates could miss a moved anonymous reference; needs a scan landing between two index writes of one commit, which no MOO program can schedule.
- 1652 live debug gauges: NOT CATCHABLE (Barn /debug/vars diagnostics).
- 1669 native telnet over WebSocket: NOT CATCHABLE (Barn-only listener option; Toast has no WebSocket listener).
- 1670, 1671, 1672, 1673, 1674, 1678: NOT CATCHABLE (CI workflow, fuzz script, Go test fixture, suite pin, moo_client test, fixture pin).

## Toast runs (in progress)
- Run 1 (lead's exact command): renumber_after_reset_skips_the_number_create_reused PASSED; both anonymous cases SKIPPED "Requires feature: anonymous" (server_version("features") on this Toast build does not list anonymous; the existing anonymous_lost_reference_calls_recycle skips the same way). Not verified by that command; rerunning with --profile toaststunt, which declares the feature.
- Run 2 (lead's command plus --profile toaststunt): 5 passed (capability_admission, renumber_after_reset_skips_the_number_create_reused, anonymous_lost_reference_calls_recycle as control, anonymous_caller_held_only_by_a_suspended_fork_stays_alive, anonymous_caller_of_suspended_fork_survives_checkpoint_restart).
