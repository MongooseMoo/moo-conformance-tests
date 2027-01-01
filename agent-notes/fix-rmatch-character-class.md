# Remove three rows where Barn's answer is better than Toast's

Plan: remove `negated_class_takes_one_byte` from `rmatch_long_multibyte_subjects`. Q: "Toast is write everywhere... except strings."

- [x] Remove the row and the comment about it. `git diff origin/main` Done when: only that row and its comment are gone. | Evidence: the diff.
- [x] Remove `no_match` and `empty_branch_after_the_limit_in_one_pass` from `pcre_match_limit` too. Q: "SO FIX THEM!" `git diff origin/main` Done when: those two rows are gone and no other row changed. | Evidence: the diff.
- [x] Run both files on Toast and on Barn master. `moo-conformance -k "capability_admission or rmatch_long or pcre_match_limit"` Done when: all pass on both. | Evidence: 13 passed on Toast 03af4fa and 13 passed on Barn 8a62908d.
- [x] Run the file on Toast. `moo-conformance -k "capability_admission or rmatch_long"` Done when: all pass. | Evidence: in the same Toast run.
- [ ] Merge the pull request once green. `gh pr checks --repo MongooseMoo/moo-conformance-tests --watch` Done when: the state is MERGED.

## Decisions and why

- On Toast `[^x]` takes one byte, half of `é`. Barn's strings are made of characters.
- Barn's linear matcher returns the right answer where Toast stops at ten million steps with an error.
- `empty_branch_after_the_limit` and `optional_group_after_the_limit` stay: without the limit error
  they end in E_MAXREC, so no server has a right answer to return, and Barn and Toast agree.
