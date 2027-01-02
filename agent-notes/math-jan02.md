<!-- codex-stop: 01a2d57a-3ce8-72b2-bbee-e3652c0b6434 -->
- [x] Verify stock managed Toast | Evidence: 11 passed, 2 deselected in 10.72s including capability admission.
- [x] Verify fixed Barn | Evidence: separate managed selections passed with admission on each issue branch. Counts were 3 for signed angles, 2 for subnormal bases, 3 for powers near one, 2 for roots, 4 for each exp branch and 2 for sine.
- [ ] Publish, pass CI and merge suite PR

# Goal
Cover Barn math issues opened January 1 and 2 in Denver time.

# State
Barn reproduced the four precision defects and the related integer heading change. Barn PRs 2796, 2797, 2805, 2806, 2807, 2808 and 2811 are open. The portable near-unity case uses 32-bit integer exponents because the reported integer literals need 64-bit MOO.

# Decisions and why
Separate worktrees and two-parent merges preserve each issue's history.

# Surprises
The open suite PR 402 also covers regex behavior and has a hold. Keep it independent. Barn reads .github/conformance-suite.sha, so adopting the new cases in CI needs a pin update.

# Next step
Follow the seven separate Barn PRs and verify the complete file against their combined changes when adopting the pin.
