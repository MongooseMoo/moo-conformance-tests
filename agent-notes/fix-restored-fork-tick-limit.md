<!-- codex-stop: 01a2a5c7-b9d4-71d0-802b-d3f2a5738aff -->
- [x] Reproduce the timing failure with the managed Toast oracle and check the repair | Evidence: An 11 second restart gap gave 29999 before the change. Admission and the test passed with Toast alone and both cross-engine directions after it.
- [ ] Publish and merge the suite correction
- [ ] Adopt the corrected test in Barn PR #2498

# Goal
Check the limit in effect when a restored fork runs, independent of the time to reconnect.

## State
The server_started callback now records the pre-dispatch value and sets the limit before the restored task can run.

## Decisions and why
Exercise an overdue fork with the harness's down_ms. Toast runs server_started before dispatching it.

## Surprises
The original case passed in a fast restart with both Toast and Barn as writers.

## Next step
Wait for suite CI and merge before adopting the correction in Barn.
