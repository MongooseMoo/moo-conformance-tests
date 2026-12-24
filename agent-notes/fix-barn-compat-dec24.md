<!-- codex-stop: 01a2a5c7-b9d4-71d0-802b-d3f2a5738aff -->
- [x] Verify coverage for eight Barn issues | Evidence: Managed WSL Toast runs with capability admission for queue_info, connection_info, argon2, WAIF identity, finally, pcre_replace, file_grep and listen.
- [x] Publish the issue fix to a separate PR against main | Evidence: MongooseMoo/moo-conformance-tests PR #363.
- [ ] Verify green checks, merge through the queue and verify merge parents

# Goal
Verify compatibility cases for the Barn issues on the managed WSL oracle.

## State
Added the runtime compatibility cases for Barn #2514, #2516–2519, #2522, #2532 and #2533.

## Decisions and why
Keep this fix independent of other issue branches. No deployment.

## Surprises
The oracle drops the uncaught error report when finally suspends. Its file search compares raw bytes without regard to ASCII case. All three profiles passed but the suite inventory rejected duplicate names at runtime_compatibility.yaml lines 11, 75 and 110. Include table variables in each name.

## Next step
Check the companion PR and verify its merge.
