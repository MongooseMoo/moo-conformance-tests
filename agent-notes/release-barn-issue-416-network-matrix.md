Plan: "yup, your ordering. take care of the stuff you can/should take care of, subagents for the rest"
- [x] Commit the network_matrix reserve_before_start rows on main (`git commit`). Done when the commit exists on release/barn-issue-416-data. | Evidence: commit "Reserve the network_matrix listener ports before the server starts" on release/barn-issue-416-data
- [x] Publish (`git push`, `gh pr create`, `gh pr merge --auto`). Done when the PR shows auto-merge enabled. | Evidence: pushed as release/barn-issue-416-network-matrix (the -data name held an older push), PR #352 opened with auto-merge enabled

# Reserve network_matrix listener ports (data for MongooseMoo/barn#416)

## Goal

Land the two network_matrix.yaml rows that use allocate_port reserve_before_start, after the harness support landed in PR #350.

## State

Split from release/barn-issue-416 because change_boundary.py takes harness and data changes separately. The rows were checked with the harness branch: Barn with the #416 change and stock WSL Toast both gave 8 passed, 4 skipped over capability admission, network_matrix and the open_network_connection shapes.

## Next step

After this merges, move Barn's .github/conformance-suite.sha on release/issue-416 and open the Barn PR.
