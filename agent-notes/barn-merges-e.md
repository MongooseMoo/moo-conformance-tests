# Barn merges batch e -> conformance tests

PRs: 1931 1936 1940 1941 1968 1969 1971 1972 1974 1975 1977 1978 1979 1980 1981 1982 1984 1987 1990 1991 1992

## Findings (in progress)

- 1931 Preserve numeric negation in parser format round trips: NOT CATCHABLE. The IR-equality check that failed lives only in Barn's fuzz test (parser/format.go FormatMOOWith has no semantic check); stored source `return 9223372036853773208;` reparses to the same value; verb_code()/unparse_ast() keep folding (FoldNumericNegation: true), so MOO-visible output is unchanged.
- 1936 Pin conformance suite: NOT CATCHABLE (CI pin file only).
- 1940 connection_name_lookup off the commit gate: CATCHABLE (part). Pre-fix server/input_processor.go:771-783 (processPreLogin) dropped a pre-login line while an earlier login task was live and suspended for a reason other than read(); Toast run_ready_tasks starts a new do_login_task. The background-lookup part is a Barn commit-gate internal. Coverage: (checking)
  - Existing: audit/divergence_input_lifecycle_decompile.yaml::do_login_command_suspend_discards_login_result uses suspend(0) and a 700 ms wait, so the line never arrives while the login task is suspended. New: audit/divergence_input_lifecycle_decompile.yaml::do_login_command_line_runs_while_earlier_login_suspended (Toast: passed, run 1).
