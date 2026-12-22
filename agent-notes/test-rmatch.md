<!-- codex-stop: 01a29bfa-8186-79b3-84ac-469971ccebcf -->
- [x] Check the reported calls and boundary controls on stock WSL Toast and Barn. | Evidence: 12 passed on Toast, 9 failed on unmodified Barn, 127 passed including this file on fixed Barn.
- [ ] Push, open the PR and follow checks.

# Goal

Cover Barn #2426 and #2427.

## State

The eleven cases in builtins/rmatch_anchors.yaml and capability admission
passed on managed stock WSL Toast. The fixed Barn build passed these cases
in the selection covering ten match and rmatch files.

## Decisions and why

Keep the shared MOO expectations in moo-conformance-tests so both servers run identical cases.

## Surprises

Toast accepts the empty match after abc for .*$ and [^x]*$ but rejects it for x*$.

## Next step

Publish with the Barn fix and follow the checks.
