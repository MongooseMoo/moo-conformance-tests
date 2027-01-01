# Remove the row that wants half a character

Plan: remove `negated_class_takes_one_byte` from `rmatch_long_multibyte_subjects`. Q: "Toast is write everywhere... except strings."

- [x] Remove the row and the comment about it. `git diff origin/main` Done when: only that row and its comment are gone. | Evidence: the diff.
- [ ] Run the file on Toast. `moo-conformance -k "capability_admission or rmatch_long"` Done when: all pass.
- [ ] Merge the pull request once green. `gh pr checks --repo MongooseMoo/moo-conformance-tests --watch` Done when: the state is MERGED.

## Decisions and why

- On Toast `[^x]` takes one byte, so it does not match the two bytes of `é`. Barn's strings are made of
  characters, and there the class matches `é`. That difference is meant, so no row demands Toast's answer.
- The other rows compare positions with `rindex()` and `length()` and pass on both engines.
