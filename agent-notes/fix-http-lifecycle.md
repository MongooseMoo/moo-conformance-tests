<!-- codex-stop: 01a27bcb-65fb-7433-8aef-40e126286c80 -->
- [x] Separate disconnect errors from the original boot assertion. | Evidence: Toast src/tasks.cc:1666 resumes the reader with E_INVARG. Barn server/input_processor.go:948 wakes pending readers. The managed case verifies both results.
- [x] Exercise the managed Toast and Barn paths. | Evidence: With admission both engines passed the 2 focused checks and 41 selected HTTP checks.

# Goal
Close a connection with a pending HTTP reader and verify both operations.

## State
Three merge groups failed with MooError.E_INVARG on the boot step. Admission and the focused case passed on each engine on the older local suite.

## Decisions and why
The wizard owns both the fork and the next eval. Catch only E_INVARG around read_http. Wait for the captured reader stack and the disconnect result in separate bounded steps. Keep the boot step unchanged.

## Surprises
The previous reader let a normal disconnect escape as an uncaught error. The failing CI reports lack wire data to establish the ordering of the traceback and boot reply.

## Next step
Track the suite revision in the next Barn merge group and its shard verdict.
