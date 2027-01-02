# The SIGPIPE row of exec_processes.yaml

Plan: "Make it so!" (Q, 2027-01-02, to changing the `programs_ignore_sigpipe` row, and opening and merging a pull request for it)

- [x] Change the row and run `_tests/server/exec_processes.yaml` with `moo-conformance --profile toaststunt`. Done when it passes on the pinned ToastStunt and on Banteng. | Evidence: 10 passed on ToastStunt, 10 passed on Banteng.
- [ ] Open the pull request with `gh pr create`. Done when its checks are green.
- [ ] Merge it with `gh pr merge`. Done when GitHub says it is merged.

## Goal

Check that programs started by `exec()` ignore SIGPIPE, on any Linux the suite runs on.

## Decisions and why

- The old row compared the error text of `/usr/bin/yes`. On GitHub's Ubuntu 26.04 runner that text is `yes: standard output: Broken pipe`, without the path, so Banteng failed the row there while ignoring the signal correctly.
- The exit status of `yes` is no better: the Rust `yes` 0.5.0 dies from SIGPIPE even when it was started with the signal ignored.
- The row now has the shell send itself SIGPIPE and then print a word. Checked with dash and bash: the word is printed when the signal is ignored, and the shell dies with status 141 when it is not.
