<!-- codex-stop: 01a29bfa-8186-79b3-84ac-469971ccebcf -->
- [x] Check the reported calls and boundary controls on stock WSL Toast and Barn. | Evidence: 12 passed on Toast, 9 failed on unmodified Barn, 127 passed including this file on fixed Barn.
- [x] Push, open the PR and follow checks. | Evidence: Suite PR #357 and Barn PR #2447 are open with gh pr checks watching both.

# Goal

Cover Barn #2426 and #2427.

## State

After adding an empty line followed by a trailing newline and a direct
comparison with forward search, all twelve cases in builtins/rmatch_anchors.yaml
and capability admission passed on managed stock WSL Toast. The fixed Barn
build passed all 128 selected checks covering ten match and rmatch files.

## Decisions and why

Keep the shared MOO expectations in moo-conformance-tests so both servers run identical cases.

## Surprises

Toast accepts the empty match after abc for .*$ and [^x]*$ but rejects it for x*$.

## Next step

Follow both PRs through the final checks. Leave both open for review.
