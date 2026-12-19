# release/barn-issue-1915: curl() conformance coverage

Plan: "fix MongooseMoo/barn issue #1915 ... before Barn's v1.0.0 release" (the team lead's brief, not Q's own words; brief-1915.md has no numbered steps)
- [x] Add curl() timeout, options-map and error-map cases to url_curl.yaml: `edit src/moo_conformance/_tests/builtins/url_curl.yaml`. Done when the file loads in the managed harness. | Evidence: collection succeeded, 70 tests selected.
- [x] Prove them on the managed WSL Toast oracle: `uv run --project <suite> --frozen moo-conformance -m "admission or conformance" -k "capability_admission or (curl_ or url_)" --server-command='/root/src/toaststunt/build-release/moo {db} {db}.new -p {port}' ...`. Done when every new case passes with capability_admission. | Evidence: `70 passed, 14873 deselected in 15.23s` on 03af4fa.
- [x] Run the same selection on Barn: `... --server-command='<barn> serve --db {db} ... --profile-id=barn-linux-testdb-outbound-on ...'`. Done when every new case passes. | Evidence: `70 passed, 14873 deselected in 13.66s`.
- [x] Commit with named paths: `git add src/moo_conformance/_tests/builtins/url_curl.yaml agent-notes/release-barn-issue-1915.md`. Done when git status is clean for these paths.

## Goal

Durable cross-engine coverage for MongooseMoo/barn#1915: positional timeouts
outside 1..curl_max_timeout raise E_INVARG; an options map rejects a third
argument, unknown options, an out-of-range "timeout" and include_headers with
full; a transfer failure returns ["error" -> E_INVARG, "message" -> STR]
(Toast src/curl.cc make_error_map, src/background.cc:97-112), not a raise.

## State

Done and committed locally. Not pushed (needs the lead's order).

## Surprises

Managed runs from /mnt/c hung in a 9p lookup; running from a copy under
/root/rel1915 inside WSL worked. Barn-side record:
barn agent-notes/release-issue-1915.md.

## Next step

Push and open the PR when ordered.
