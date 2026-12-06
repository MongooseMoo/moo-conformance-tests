<!-- codex-stop: 01a24a32-d762-7803-8854-aff2eba97c2d -->
- [x] Audit recent merged Barn PRs against shared conformance coverage. | Evidence: all 34 dispositions appear below.
- [x] Add and verify missing MOO cases on the Toast oracle. | Evidence: the 31 new YAML cases passed in one managed run with bundled Test.db and anonymous support enabled.
- [x] Open a conformance PR. | Evidence: MongooseMoo/moo-conformance-tests#327.
- [x] Check that the PR exercises the shared cases in CI. | Evidence: run 47622966538 passed trusted validation and entered the full suite on all three Toast profiles. GitHub reports final results on PR #327.

# Goal

Capture observable behavior missing from the shared suite for the 34 Barn PRs merged to master on December 6, 2026 from midnight through 07:08:44 UTC, inclusive.

## State

Read changed paths for all 34 merges. Twenty Barn-local YAML files contain language and builtin regression fixtures. The shared suite already covers the WAIF object arguments in #1903 and the two-fork cancellation survivor in #1829 (builtins/task_management.yaml).

Added 31 MOO cases in 14 suites. All ran successfully on managed Toast, alongside capability admission and the harness's two task CPU checks (34 passed).

Tested the same selection against the audited Barn master. The resume case waits for a suspended stack, passes both references in one list, clears the sender's local copy, and runs GC. The receiver checks anonymous validity and parentage, then WAIF class identity. Toast returned [1, 1, 1]. Barn returned [0, 0, 1] and passed the other 30 new cases. The first version called parents() on the invalid anonymous value and reported E_INVARG.

## Merge inventory

| Barn PRs | Shared assertions added or existing disposition |
| --- | --- |
| #1801, #1805, #1807 | Dynamic WAIF names with a second colon, ASCII-only property and verb lookup across inheritance, and exact spelling and order in enumeration. Existing properties.yaml also checks definition order. |
| #1812, #1825, #1892, #1900 | Ownership listing after recycle/recreate, inclusive recycled-slot searches, the allocation boundary before and after reset, invalid start types and zero versus omitted location base. |
| #1814, #1830, #1902 | Self-splice failure before suffix effects, splice tick position, independent list branches and byte size, and range assignment error order, messages and typed payloads. |
| #1818, #1897 | Deliver nested anonymous and WAIF references across resume and GC, and keep shared WAIF map entries alive across replacement/deletion. |
| #1819 | Decoded key bytes, duplicate keys, raw UTF-8, comments, embedded errors and mixed array/object depth. |
| #1820, #1822, #1823 | Recycle a parent shared by anonymous siblings and inspect parent order, overridden and inherited values, and membership. Reject both forms of reparenting when a created grandchild defines a conflicting property. |
| #1828 | Final newline anchors, vertical-tab whitespace, shared named captures and numbering after branch reset. |
| #1831 | Compare used and unused coordinates in a longer second endpoint. The short-second-endpoint verdict varied on pinned Toast; the shared suite cannot require Barn's deterministic error there. |
| #1893, #1894, #1896 | Grouping around builtins, collection-loop syntax, malformed numeric and string diagnostics, folded verb source, tick cost and signed zero. |
| #1895, #1898 | Folded and exact key lookup after replacement, old map aliases, first matching value in key order, and relational ASCII string comparisons. |
| #1899 | Caught tracebacks across nested create/initialize/move/accept and eval, including the catching verb. |
| #1829, #1903 | Existing shared cases. task_management.yaml checks the surviving delayed fork, and conformance PR #324 covers the WAIF object arguments. |
| #1813, #1901 | Store image retention and WAIF read-lock sharing. Their Go tests observe storage and synchronization internals. |
| #1832, #1889, #1891, #1908, #1909, #1910 | Scheduler and coverage fixture changes, operator metrics and flight recorder, private Goodput diagnostics and CI scheduling. No new shared MOO behavior. |

## Decisions and why

Use GitHub merge times for the cutoff. A separate worktree based on conformance main keeps local drafts and environment files out of the PR.

## Surprises

Barn carries regression YAML in its own repository for many of these PRs.

## Next step

Follow the final PR head through all three Toast profiles. Stop at the open PR.
