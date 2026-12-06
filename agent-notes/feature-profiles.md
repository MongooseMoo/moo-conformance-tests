# Feature-annotated tests and engine profiles

## Goal (Q, 2026-11-22)

Run the conformance suite against every MOO variant and learn what each one can do.
Tests are annotated with the features they require. The harness runs only the tests
whose features the selected engine has. Engine profiles feed future Barn profiles.
Explicitly NOT a classifier that decides at run time which tests run.

Not included unless Q orders it: commit, push, PR, anything on Codex's branch
`conformance/multi-engine-profiles` (worktree C:/Users/Q/code/mct-multi-engine-profiles).

## State

Branch `feat/feature-profiles`, worktree C:/Users/Q/code/mct-feature-profiles, from
origin/main. Nothing committed.

Built and passing (harness unit tests: 700 passed, 9 skipped):
- `src/moo_conformance/features.yaml`: the feature vocabulary. Unknown names fail to load.
- `requires` on a test and on a table row (`{requires: {...}}` ending a list row, or a
  `requires` key in a mapping row; product tables union their axis rows).
- `src/moo_conformance/profiles/*.yaml`: toaststunt, barn, lambdamoo-1.9.0alpha,
  lambdamoo-1.9.0alpha-extensions, waterpoint. Each declares every feature, three
  options and the full builtin list, with the probe evidence in its header comments.
- `--profile` deselects at collection every test whose declared needs the profile
  lacks; `--profile-report` writes per-feature results. Without a profile the whole
  suite runs as before (new features count as present).
- `tools/`: jev_features.py (Jev client), jev_eval_sample.py / jev_eval_score.py
  (eval), apply_features.py (writes annotations by PyYAML node position, keeps every
  other byte and each file's line endings, refuses any edit that changes more than
  requires), probe_profile.py (profile evidence), make_portable_db.py (LambdaMOO login
  fixture, identical to Codex's Portable.db).
- The four matrix suites get exact row requires from toast_semantic_matrix_generator
  (map values -> maps, bool values -> booleans).

Annotation sources and measured quality:
- Jev (typesafe/jev-1.14) on whole non-table tests, thresholds in tools/jev_thresholds.json
  chosen on tools/jev_eval (200 tests, two blind Opus readers, 2394/2400 agreement).
  Held-out tools/jev_holdout (200 more, 2199/2200 agreement), scored on the run that was
  applied: maps P0.95 R0.88, waifs 1/1, anonymous P0.95 R1, booleans 1/1, bitwise 1/1,
  index_extensions 1/1, for_key_value 1/1, primitive_prototypes 1/1 (2 positives),
  unicode P0.57 R1, 64bit 1/1 (2 positives). Jev is not deterministic: the same
  questions differ by up to 0.19 between runs.
- multiple_inheritance: no Jev threshold worked (best P0.91 R0.59). Two readers labelled
  all 251 candidate tests (create({..}), parents(, chparent(s)(): 112 yes, 139 no, 0 disputes.
- Table templates and rows: Jev scored badly on single rows (maps P0.48). Two readers
  labelled all 1896 template/row items of 220 tables; 29 disputed pairs left unannotated,
  listed in tools/table_labels/disputes.json.
- toast_db_format: rule, server_db header Format Version 5 or higher.
- builtins: every ToastStunt builtin called in a test's code (not name/description/expect).
- Total Jev cost about $0.60.

Engine runs in progress (WSL, managed, logs /tmp/fp-runs): toaststunt, barn,
lambdamoo-1.9.0alpha. Still to run: lambdamoo-1.9.0alpha-extensions, waterpoint.

## Decisions and why

- Annotations are authored once and committed; the harness never calls Jev or probes to
  choose tests (Q's design).
- Table rows carry their own requires, because a template-level mark took every
  expanded case off an engine (verb_code_call_shapes: 2793 cases for one map row).
- No ruamel round trip: it changed 274 of 659 suites, including a float spelling in an
  expected value (audit/divergence_utility_builtins.yaml).
- Generated matrix suites are annotated by their generator, never by hand.
- LambdaMOO waifs are false: new_waif() exists in the extension builds but WAIF is
  undefined and `x.:foo` is a syntax error, which the waif tests use.

## Surprises

- ToastStunt's server_version("features") list is empty (VERSION_FEATURES undefined).
- 16 of 229 generated_builtins files already differ from builtin_io_generator output
  against ~/src/toaststunt b67f307; they are annotated like any committed suite.
- Windows `uv sync` rewrote uv.lock from the global uv config; restored. Use --frozen.
- Readers repeatedly wrote their labels in one batch instead of appending per item.

Run results (WSL /tmp/fp-runs, 2026-11-22; read 2026-11-28):
- toaststunt: 14212 passed, 14 failed (signal tests), 53 skipped, 56 deselected.
- barn: 14240 passed, 3 failed, 53 skipped, 39 deselected.
- lambdamoo-1.9.0alpha: 4443 passed, 2166 failed, 7582 deselected.
  ~1940 failures are E_ARGS: Lambda has the builtin but not ToastStunt's longer
  signature (create 3/4 args 1444, index/rindex offset 160, value_hash, notify 4 args,
  task_stack 3 args, unlisten 2 args, is_member 3 args, ftime(arg), move position,
  shutdown 2 args). Others: missed booleans annotations (basic/types.yaml), list `+`
  concatenation (no vocabulary feature), and real behaviour differences (messages,
  function_info signatures, encode_binary hex case) which stay as findings.
  Failure extraction: scratchpad parse_failures.py over the pytest log.

## Decisions (2026-11-28)

- Builtin arity: profiles record each builtin's [min, max] from function_info();
  apply_features writes `name/N` in requires.builtins when a test calls a builtin with
  N args that ToastStunt accepts but some profiled engine does not. Calls invalid on
  every engine stay selectable.

Done 2026-11-28:
- apply_features from HEAD YAML reproduces all 373 annotated suites byte for byte
  (scratch worktree C:/Users/Q/code/.worktrees/mct-fp-repro, toastcore submodule inited).
- Arity built: features.split_builtin/accepts, Profile.builtins {name: (min, max)},
  _has_builtin checks function_info range for name/N, schema allows name/N in builtins,
  probe_profile emits ranges, apply_features.arity_specs, generator writes is_member/3,
  index/4, rindex/4. All five profiles re-probed (WSL /tmp/fp-probe, same binaries as
  the Nov 22 runs; builtin names identical) and spliced. Re-annotation: 387 files, the
  only change vs before is added name/N (25 builtins, checked semantically).

## Surprises (2026-11-28)

- The Nov 22 run reports predate the final annotations (runs ended 16:39-17:01;
  features.yaml 19:08, profiles 19:39). Current Lambda selection is 5269, not 6753.
- WSL `uv run` in the worktree replaces the Windows .venv and Windows uv then cannot
  delete the Linux lib64 symlink. Run WSL with UV_PROJECT_ENVIRONMENT=/tmp/fp-venv.

- Unit tests updated (mapping builtins, name/N cases, realistic function_info fake in
  test_restart_server_command): 703 passed, 9 skipped. Generator --check passes.
- booleans literal rule in apply_features (true/false outside MOO strings): matched 55
  tests, all real; only basic/types.yaml gained annotations (4 tests Jev scored < 0.7).
- With arity, Lambda selects 4770 (was 5269 before arity, 6753 in the stale run).
- Fresh runs started 2026-11-28 in WSL (scratchpad run_profile.sh, output
  /tmp/fp-runs2/<profile>.{log,json}): lambdamoo-1.9.0alpha, -extensions, waterpoint.
  They collected before the types.yaml change.

- maps literal rule (`->` or a standalone `[]` outside MOO strings): 34 new items, all
  real map literals (incl. verbs_call_shapes map row the table readers missed).
  outside_strings keeps positions (strings -> same-length S) after a blanking bug made
  "x"["foo"] look like [].
- New vocabulary features list_addition and string_collections (ToastStunt `+` with a
  list operand; `in`/`for` over a string). Probed: toaststunt and barn true, all three
  LambdaMOO builds false (E_TYPE). Annotation: two readers (A, B) label 387 candidates
  from tools/syntax_candidates.py (brief tools/syntax_labels/LABELING.md); agents
  syntax-reader-{a,b}-{00,01} started ~12:20, output tools/syntax_labels/labels-*.jsonl.
  apply_features takes features both readers agree on.
- Lambda selection after maps rule: 4756.

- Readers done: 387/387 each, full agreement (list_addition 11, string_collections 7,
  0 disputes; tools/syntax_labels/disputes.json empty). Re-annotated from HEAD: only
  those 18 additions, no removals. 703 unit tests pass, generator --check ok.
- Collection now: lambdamoo-1.9.0alpha 4740, -extensions 4774, waterpoint 4774,
  toaststunt 14279 (unchanged), barn 14296 (unchanged).
- The 11:59 runs were stopped at ~20% (stale selection); partial logs kept in
  /tmp/fp-runs2/partial-stale. Final runs restarted ~12:45, same script/output paths.
- WSL is shared with Barn's GitHub runners (load ~23); a Lambda run takes ~2 h there.
- Possible LambdaMOO 1.9.0alpha bug: {a, b, @c} = {1, 2, 3, 4, 5} binds c = {3, 4}
  (language/scatter.yaml rest cases, Nov 22 run). Confirm in the final run.

- First relaunch died at once (bash -c lacks uv on PATH; use bash -lc). Runs relaunched
  12:30 WSL time.
- Bringing the work up to main (1b92f39): scratch worktree mct-fp-repro reset to
  origin/main with this branch's non-YAML files copied in (main touched none of them).
  tools/changed_cases.py: 223 changed tests, 28 changed table items vs 1ac94b2. Jev
  scored the 223 ($0.0137), appended to tools/jev_all.jsonl (later lines win).
  tools/update_batches.py wrote batch-update.jsonl: table_labels 28, mi_labels 9,
  syntax_labels 30. Readers update-reader-a/-b label them (labels-{a,b}-update.jsonl).

- Update readers done: table 28 (1 dispute: create_negative_owner row2 `create(#0, #-2, 0)`
  anonymous a=no b=yes, recorded in table_labels/disputes.json; the create rule adds
  anonymous anyway), mi 9 (8 yes, agreed), syntax 30 (0, agreed). apply_features on
  main's YAML in mct-fp-repro: 409 files; every suite main did not change is byte-identical
  to this worktree. 704 unit tests pass, generator --check ok there.
- 12:46: WSL out of memory (31.2/32 GB used, 32 GB swap full; Barn GitHub runners'
  `barn eval` jobs hold ~27 GB). The extensions run aborted at its 6th test with ENOMEM
  starting the managed server. Failures saying "Cannot allocate memory" are machine
  faults, not findings.

- ~13:00: WSL stopped responding (out of memory). Q set .wslconfig to memory=64GB
  processors=16 ("maybe 64 gb/16?", then "check and restart"). wsl --shutdown; VM back
  with 16 CPUs / 62 GB. The 13 GitHub runners restart by themselves (Windows scheduled
  tasks "GitHub Actions Runner - ...", run-hidden.vbs); all 13 listeners came back.
  /tmp survived (engine binaries, /tmp/fp-venv). The in-flight runs were lost.
- Worktree moved to main: `git stash push -u` (stash "feature-profiles before ff to main
  2026-11-28" kept as backup), `git merge --ff-only origin/main` -> 09c2210 (main had
  moved past 1b92f39 by two suites), copied mct-fp-repro's files in, re-annotated from
  main's clean YAML: 4 new tests Jev-scored, 411 files, all others identical to
  mct-fp-repro. 704 unit tests pass, generator --check ok. Branch is now current.
- Known Jev miss: queued_tasks_waiting_variables indexes the task variable map, Jev maps
  0.37 (< 0.55). No engine's selection changes (queued_tasks/1 deselects it already).
- Selection on 09c2210: alpha 4885, -extensions 4919, waterpoint 4919, toaststunt
  14505, barn 14522 of 14561.
- Final runs launched (scratchpad run_profile.sh, run_toast.sh) -> WSL /tmp/fp-runs3.

- Final runs (/tmp/fp-runs3, 2026-11-28): toaststunt 14503 passed, 0 failed, 2 skipped;
  alpha 206 failed / 4534 passed; -extensions 258 / 4515; waterpoint 217 / 4556. No
  machine faults (no ENOMEM, no refused connections). 267 distinct failing tests
  (scratchpad union3.txt). Scatter bug confirmed on alpha and -extensions (not
  waterpoint): {a, b, @c} = {1, 2, 3, 4, 5} binds c = {3, 4}; 9 tests.
- Annotation gaps found and fixed in apply_features (re-annotated from clean YAML; diff
  vs before is additions only, plus error_dump_persistence's existing suite builtins
  list rewritten in flow style):
  - `.a` is ToastStunt's anonymous flag (db_properties.cc BP_A -> FLAG_ANONYMOUS):
    rule `.a` outside strings -> anonymous.
  - function_info("name") names a builtin in a string: added to builtins.
  - New feature toast_errors (E_FILE, E_EXEC, E_INTRPT; Toast structures.h:73, Lambda's
    table ends at E_FLOAT). Probed: toaststunt, barn true; three LambdaMOO builds false
    (E_VARNF). Rule: the names outside strings.
  The 12 tests these deselect on alpha all failed there; none passed. Selection now:
  alpha 4873, -extensions 4907, waterpoint 4907, toaststunt 14505, barn 14522.
- open_network_connection E_PERM on LambdaMOO is a behaviour difference, not a suite
  defect: LambdaMOO registers it 0..-1 with no types (server.c:1890) and without
  OUTBOUND_NETWORK the body returns E_PERM (server.c:1485 #else). ToastStunt checks
  count and types at dispatch. (My first report to Q said otherwise; corrected.)

## Decisions (2026-11-28, Q: "make it so, draft everything", "do the work, all of it")

- Float digits (Q: "the float digits thing is a toast bug"). Narrowed by source:
  LambdaMOO tostr prints DBL_DIG (15) too; toliteral and decompile raise precision
  until the text reads back (streams.c:163 stream_unparse_float). ToastStunt uses
  DBL_DIG everywhere (list.cc:463), and saves verb code through the same printer, so a
  checkpoint changes float literals in verbs. Suite now expects read-back text for
  toliteral/verb_code in 4 tests (float_formatting toliteral_float_reads_back_exactly,
  set_verb_code_float_literal_verb_code_reads_back_exactly, float_boundary_authority,
  float_boundary_dump_persistence; the latter's old 1.79769313486232e+308 reads back as
  infinity). tostr tests unchanged. ToastStunt and Barn (barn#840 copied Toast) will
  fail these 4. Content fixes are scripted in scratchpad content_fixes.py (exact
  replacements, applied before apply_features on clean YAML).
- tools/corrections.json: explicit features for misses, each with evidence
  (rename_clash row8 anonymous, queued_tasks_waiting_variables maps).
- Server-hook rule: a Format 4 canned database's #0 hook verbs (do_login_command,
  handle_uncaught_error, ...) run before any step, so their builtins are required.
  disk_size_selection timed out on LambdaMOO because its login calls switch_player.
- apply_features bug fixed: replacing a suite requires block dropped comment lines
  that followed it (last_move_anon_checkpoint lost 4); now kept, and a comment inside
  the block stops the run. Checked: no comment from main missing in any suite.
- Selection now: alpha 4862, -extensions 4894, waterpoint 4894, toaststunt 14505, barn
  14522. Every test removed since the final runs had failed (or skipped) there.
  crash_prevention building_long_nested_list timeout: LambdaMOO has no list size
  quota, so the loop runs until timeout; behaviour difference.
- Issue drafts (not posted) by subagent engine-issue-drafter in
  C:/Users/Q/code/moo-engine-issue-drafts/. Scatter: already fixed on wrog/lambdamoo
  dev (e0a6ee7), not in main/v1.9.0alpha. moo_client.exe flags are -port/-cmd, not
  the -p/-c the project CLAUDE.md shows (drafter's finding; to check and raise with Q).

- Landing (2026-11-28): CI's change-boundary check (src/moo_conformance/
  change_boundary.py, run from main) refuses a PR that mixes controller and data
  paths, and refuses unclassified paths. So three PRs, merged in order:
  1. #307 ci/classify-feature-profile-paths: features.yaml, profiles/*.yaml, tools/
     -> controller (worktree C:/Users/Q/code/.worktrees/mct-classify).
  2. #306 feat/feature-profiles: controller only. Its boundary check now passes
     with the merged classifier in its base.
  3. data/feature-annotations (worktree C:/Users/Q/code/.worktrees/mct-annotations):
     annotated YAML + float fixes + Portable.db, staged but not committed: the
     pre-commit duplicate lint runs that branch's own (main's) lint, which does not
     ignore requires, until #306 is on main. Commit and PR it then (no --no-verify).
- Duplicate lint now ignores requires (DEFAULT_IGNORED_KEYS; the CLI used its own
  hard-coded keys). Annotation had hidden three real duplicate pairs.
- ruff and mypy run in CI's controller lane; the tools and tests now pass ruff (format
  applied to new files only). Re-annotation after the format is byte-identical.

- #307 is merged on main with two parents. Both required checks passed on the
  reviewed head before the merge.
- Drafts written (not posted), C:/Users/Q/code/moo-engine-issue-drafts/: 01-03 issue
  drafts (source lines spot-checked), 04 Codex-branch reconciliation, 05 MOO-family
  docs/CLAUDE.md wording for approval, 06 LambdaMOO CI plan, 07 Barn profile notes.
  Capability matrix page: https://claude.ai/artifact/M53CC84j4q69mTWaCEPnJj (built by
  scratchpad matrix/build_matrix.py from the profiles).
- Barn: /tmp/fp-barn was the Nov 22 binary (112 failures at 67% from tests written for
  later Barn fixes; log kept as /tmp/fp-runs3/barn-stale-nov22-binary.log). Built Barn
  origin/master 6820f211 as /tmp/fp-barn-master; its probe matches profiles/barn.yaml
  exactly. Full run uses /tmp/fp-combined (#306 code + data branch YAML), 14522
  selected, output /tmp/fp-runs3/barn.{log,json}.

- Barn origin/master 6820f211, full annotated run (/tmp/fp-combined): 14494 passed,
  7 failed, 21 skipped. Failures: the 4 float read-back tests (by design) and 3
  task_scheduling_toast_oracle restart tests (E_RANGE after restart; the delayed-fork
  one also failed on Nov 22). Barn findings, not annotation.
- New feature misplaced_anchor_errors (Q: "make into a vocab feature"): match()/rmatch()
  raise E_INVARG for a misplaced ^ or $. Probed: toaststunt, barn, 1.9.0alpha true;
  -extensions and waterpoint (PCRE) false. Set only via tools/corrections.json on the 9
  tests that expect that E_INVARG (8 in match_misplaced_dollar.yaml,
  match_rmatch.yaml::match_misplaced_caret_is_invalid). The manual says a misplaced
  anchor fails to match; it does not call it an error.
- probe_all.sh now takes Portable.db from the data worktree and Barn from
  /tmp/fp-barn-master.
- OUTBOUND_NETWORK (Q: "I bet we do have outbound support ... you just didn't set it
  properly"): all three LambdaMOO builds compile `#define OUTBOUND_NETWORK OBN_OFF`
  (options.h:423) = built in, off until the +O flag (options.h:409-415). My runs
  lacked +O. The initial loopback probe raised E_PERM on alpha without +O and
  returned a different result with +O. Profiles now true for all five.
  LambdaMOO reruns with +O: /tmp/fp-runs4 (run_profile.sh, REPO=/tmp/fp-combined).
  The shared resolver now distinguishes the runtime flag from OBN_OFF and
  OBN_ON using the argument check on the Lambda-family engines. The profile
  authoring tool probes Toast's runtime flag using local URL encoding and
  propagates failed or malformed probe results. The focused controller unit
  run reported 27 passes. Live-engine PR CI still needs verification.
- Float literal length (Q, 2026-11-28: implementation-dependent and discoverable at
  runtime, so a vocabulary feature; main must keep passing on ToastStunt, whose bug is
  not filed or fixed). Feature float_literals_read_back, probed live by the harness
  without a profile (test_conformance._has_feature) and by probe_profile:
  tofloat(toliteral(1.0 / 3.0)) == 1.0 / 3.0. Probed: toaststunt, barn false; the three
  LambdaMOO builds true. The four ToastStunt 15-digit tests keep their expectations and
  gain skip_if: "feature.float_literals_read_back"; each has a read-back twin that
  requires the feature (tools/corrections.json). Twins are written by scratchpad
  content_fixes.py on main's YAML before apply_features. ToastStunt CI (no profile)
  probes false, runs the originals, skips the twins: main stays green.
- Regenerating the data branch: the matrix generator now needs --annotate-features.
- +O reruns (/tmp/fp-runs4, data before the float twins): alpha 189 failed / 4539
  passed, -extensions 229 / 4520. +O fixed the 3 open_network_connection type/arity
  tests on each build. waterpoint's run aborted at 96%: ManagedServerLifecycleError
  "port still bound 30.0s after the previous server exited" after
  dump_database_hook_order (LambdaMOO forks for checkpoints); log kept as
  waterpoint-aborted.log, rerun running. alpha's signals_ignored SIGPIPE/SIGCHLD
  never ran before (the run3 session ended at SIGFPE); all three now fail with
  "Managed server exited unexpectedly", return code 0: LambdaMOO exits on signals
  ToastStunt ignores (observed, source not read).
- waterpoint with +O: the full run aborts at 96% every time (twice, and again with
  checkpoint_started_observes_completed_dump_caller deselected, at the next
  checkpoint-restart test, dump_persistence). Ruled out by direct test: a plain dump +
  SIGTERM, a queued fork + dump + SIGTERM, failed name lookups (lookup process restarts
  but does not hold the port); the failing test passes alone. Without +O (run3) waterpoint
  ran to completion. Cause open; next: capture describe_port_sockets / ps at the moment
  of the abort inside a full run.
- #306: all 17 checks green on the head with float_literals_read_back. Waiting on Q's
  merge (permission classifier blocks `gh pr merge`).

## Merging everything (Q, 2026-12-06: "get all the prs merged (in the right order,
## considering what Barn has merged) ... we might need to update 306")

- Barn CI runs the suite from conformance main HEAD (barn .github/workflows/ci.yml
  `git ls-remote ... refs/heads/main`), so a test PR merges only after its Barn fix.
- Barn fixes merged: #315 (barn#1367), #321 (barn#1518), #325 (barn#1906),
  #328 (barn#1933). #330 needs barn#1944, still open: held.
- #316 (Windows tree kill, harness only): red CI was apt failing to reach
  security.ubuntu.com, not the change; branch updated from main to rerun.
- #306: merged origin/main (48 commits) cleanly. Locally: 738 unit tests pass,
  14739 collected, duplicate lint, ruff pass. mypy's one error (plugin.py:500
  os.geteuid) is main's line from 2026-10-26 and only appears on Windows.
  Without --profile the suite runs as before, so Barn CI is unaffected.
- Order: #306 -> #321, #325, #328, #315 (data, Barn fixed) -> #316 -> annotation
  inputs PR -> annotation data PR -> #330 once barn#1944 merges.
- Branch protection requires PRs up to date with main: one PR at a time
  (update, CI, merge). #306 pushed with auto-merge on.
- Data rebuild in scratch worktree C:/Users/Q/code/.worktrees/mct-annot-rebuild
  (detached at #306 head; old tree for comparison at ../mct-old-09c2210).
  content_fixes.py (copied from the 2026-11-28 scratchpad) twinned the 4 float
  tests. changed_cases vs 09c2210: 189 tests, 3 table items. Jev scored the 189
  ($0.0123), appended to tools/jev_all.jsonl.
- Surprise: update_batches.py wrote batch-update.jsonl over the batch that already
  has reader labels. Fixed: it takes a batch NAME and refuses an existing one.
  New batches are `update2` (3 table, 3 mi, 31 syntax items); two readers label them
  into labels-{a,b}-update2.jsonl.
- These inputs and the tool fix are controller paths: they land as their own PR
  before the data PR.
- Readers A and B: 37/37 each, 0 disputes (multiple_inheritance on the 3
  descendant_property_conflict table items and 2 mi tests; no syntax features).
- Rebuilt: generator --annotate-features, apply_features. 415 suites main did not
  change are byte-identical to the old data worktree's edits. Loading every changed
  suite before/after with requires removed: only the 4 float-twin files differ.
  738 unit tests, 14743 collected, duplicate lint, profile contract guard, ruff pass.
- Branches (both from #306 head, rebased onto main once #306 merges):
  data/annotation-inputs-dec06 (tools/, this note; worktree .worktrees/mct-annot-inputs)
  and data/feature-annotations-main (YAML + Portable.db; worktree
  .worktrees/mct-annot-rebuild). The old data/feature-annotations worktree
  (.worktrees/mct-annotations) holds the superseded uncommitted edits.
- Surprise: app mongoosemoo-barn-repair-worker merges barn-fix/* test PRs itself
  once their Barn fix lands (#328 19:18Z, #325 19:33Z). Each merge left #306
  BEHIND after its green CI; #306 re-merged main and pushed twice. Leave
  barn-fix/* PRs (#321) to the bot unless it does not take them.
- #306 merged 20:04Z (third green run). Both annotation branches rebased onto
  main cleanly. update_batches.py had been rewritten with CRLF by Path.write_text
  on Windows; restored to LF. #315 updated from main, auto-merge on.
- #315 merged 20:23Z. #316 updated from main, auto-merge on.

## Data PR ready to merge (Q, 2026-12-06: "can we take charge of this now? Getting
## the data pr updated and ready to merge?")

Done = inputs PR and data PR open, current, CI green, and full runs of all five
profiles on the data branch show the annotations hold; annotation gaps fixed.
Merging not included.

- WSL /tmp was wiped (all Nov 28 engine builds gone). Rebuilt under /root/fp-engines
  (scratchpad build_engines.sh): alpha and extensions from wrog/lambdamoo dc11b0f,
  waterpoint from xythian/wp-lambdamoo f05ba23 with Codex's lambda_profiles flags,
  Barn origin/master 6b564cc1.
- Probes (scratchpad probe_all.sh -> /root/fp-probe): toaststunt, alpha, extensions,
  waterpoint match their profiles in every probed value. Barn: probe has
  coverage_start/stop and file_writelines the profile lacks, and lacks spellcheck,
  which Barn registers only with `go build -tags aspell` (Barn CI does). Rebuilding
  Barn with the tag, then updating profiles/barn.yaml in the inputs PR.
- Barn rebuilt with -tags aspell: spellcheck back; profiles/barn.yaml gained the
  three new builtins (committed on the inputs branch).
- Full runs: scratchpad run_all.sh, all five in parallel in WSL on a copy of the
  data branch (/root/fp-combined) -> /root/fp-runs5/<profile>.{log,json}. First
  attempt copied nothing: the worktree's .git file names a Windows path WSL git
  cannot open; now Windows git makes scratchpad combined.tar and WSL extracts it.
- Runs (/root/fp-runs5): toaststunt 14686 passed, 2 skipped. barn 1 failed
  (suspended_payload_lifetime resume_value_keeps_nested_anonymous_and_waif_references_live,
  [0, 0, 1] for [1, 1, 1]; unchanged test, Barn behaviour). alpha 222 failed / 4563
  passed, extensions 264 / 4544, waterpoint 203 / 4559.
- Annotation gap: toliteral_newline_string (chr) and the other tests #315, #325,
  #328 brought were rebased in unannotated (they merged after the first rebuild).
  changed_cases vs edd436f: 18 tests; Jev scored ($0.0014); syntax batch update3
  (16 items), readers agree, no features. Data branch to be re-annotated.
- Surprise: each LambdaMOO-family run stopped early (plugin.py:121 ends the session
  at the first managed-server lifecycle failure; since 2026-08-05): ~146 selected
  tests never ran. alpha/extensions: signals_default_usr1 sends SIGUSR1, which
  LambdaMOO handles as shutdown (server.c:331 shutdown_signal; waterpoint
  server.c:333 too); ToastStunt dispatches #0:handle_signal or reopens the log
  (server.cc:394, 474). Waterpoint: the known "port still bound 30s" after
  dump_database_hook_order checkpoint_started_observes_completed_dump_caller.
- signals_checkpoint failures on LambdaMOO assert Test.db.new, but those runs use
  Portable.db (writes Portable.db.new): a fixture-name mismatch, not behaviour.
- #330 merged 21:01Z (by ctoth, after barn#1944 at 20:09Z): two new waif.yaml tests
  with no inputs made apply_features stop midway ("no Jev result"). Jev scored them;
  batches update4 (mi 2, syntax 2), readers update4-reader-a/-b labelling.
  update_batches.py now writes no file for an empty batch (it wrote two).
- Every test merged to main after the data branch is annotated arrives
  unannotated; main keeps moving (repair worker, Q's merges), so the data PR is
  re-annotated against main right before it merges.
- update4 readers: 4/4 agree, no features.
- Q chose (question tool, 2026-12-06) "New vocab feature" for SIGUSR1: added
  usr1_user_signal (features.yaml), true for toaststunt and barn (barn
  server/signals_unix.go:38, signals.go:26), false for the three LambdaMOO builds,
  set via tools/corrections.json on signals_default_usr1, both signals_log_rotation
  templates and signals_user_hooks axis0.row0 (SIGUSR1).
- Found on main (from #316): on Windows 16 unit tests fail; server.py:532 stop()
  reads self._process.pid for taskkill and the test fakes (_FakeProcess,
  _ShutdownDumpProcess) have no pid; same 16 fail without this branch's changes.
  CI (Linux) does not see it. Fixed in #332 (fix/windows-stop-real-popen,
  worktree .worktrees/mct-stop-popen): taskkill only for an instance of the real
  Popen class kept at import; Windows unit tests 738 passed.
- Data branch re-annotated on main 2cb409f (after #330) with all inputs: 453 files,
  only requires changes beyond the 4 float twins. It needs #331's features.yaml
  (usr1_user_signal) to load, so #331 merges first. Second full runs on the data
  tree plus #331's vocabulary and profiles: /root/fp-runs6 (scratchpad
  combined.tar). Waterpoint socket watcher: scratchpad wp_watch.sh ->
  /root/fp-runs6/wp-sockets.log.
- Runs6: toaststunt 14701 passed, 2 skipped; barn the same 1 failure
  (suspended_payload_lifetime resume_value...; also fails on Barn master 8d6dbeb2).
  Barn CI never ran it: Barn pins the suite (.github/conformance-suite.sha =
  bf5bed3, our #326) and tested-tree (action.yml:38) keys a pass on the source
  tree hash + pin. Q chose "Fix + move pin"; agent barn-resume-gc-fixer works in
  C:/Users/Q/code/.worktrees/barn-resume-gc (branch fix/resume-value-gc-root).
  My earlier statement that Barn CI runs suite main was wrong (read from an old
  Barn worktree).
- Waterpoint abort found: at dump_database_hook_order
  checkpoint_started_observes_completed_dump_caller two "(MOO checkpointer)"
  children (forked 15:39:58) never finish: gdb shows write_task_queue ->
  write_suspended_task (tasks.c:1418) -> write_activ -> write_rt_env
  (execute.c:3145) -> dbio_write_var list headers, writing ~31 MB/s without end
  (4 GB each into the deleted dump). They keep the listening socket, so the port
  stays bound and plugin.py ends the session. Killed both. Which suspended task's
  value loops is not known yet.

## Next step

Full --profile runs of all five engines on data/feature-annotations-main; fix
annotation gaps; open the inputs PR, then the data PR.
