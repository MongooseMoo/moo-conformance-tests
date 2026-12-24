<!-- codex-stop: 01a2a5c7-b9d4-71d0-802b-d3f2a5738aff -->
- [x] Reproduce two concurrent managed sessions selecting a port during a restart and prevent the collision | Evidence: The test body on head1 returned 10957 twice on main. It returned 10957, 10958, 10959 and 10957 with the fix.
- [ ] Publish and merge the harness fix
- [ ] Adopt the merged suite in Barn

# Goal
Keep competing managed sessions on the same Linux node from claiming a restarting server's port.

## State
Barn job 159383105502 timed out after Barn failed to bind 127.0.0.1:10957.

## Decisions and why
The managed server reuses its chosen port. Protect the whole lifetime, including the interval between the bind probe and the restart.

## Surprises
The log did not identify the competing socket. The probe does not reserve the port while a server is down.

## Next step
Follow the harness PR and update the Barn pin after it merges.
