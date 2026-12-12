# barn-known-difference-features

## Goal
Barn's own conformance files (Barn repo tests/mongoose-conformance) name three
Barn known differences in skip_if: bracketed_first_index_before_property,
unfolded_double_negation, no_waif_colon_property. The closed feature vocabulary
(features.yaml, check_feature_names) rejects them, so those files fail
validate_test_suite, which crashed Barn's fuzz builtin census. Q decided the
suite adds the three names.

## State
Done on this branch: the three names in src/moo_conformance/features.yaml
(annotate: false) and in all five profiles (barn true, the others false).
Checked: pytest tests (738 passed, 9 skipped), ruff, mypy --platform linux,
collect-only over the packaged tests (14911 collected), moo-lint-duplicates
(baseline matched). Barn's tests/ validate with 0 failing files against this
branch together with Barn branch fix/census-suite-features.

## Decisions and why
- annotate: false: they are declared by hand from Barn's manifest, not inferred
  from test content.
- Values: Barn's manifest reports each true (Barn profile/manifest.go
  KnownDifferences); no other engine has them.

## Surprises
- mypy on Windows reports os.geteuid in plugin.py:500; CI runs on Linux, so
  `mypy --platform linux` is the matching local check.

## Next step
Lead pushes and opens the PR. After it merges, Barn bumps
.github/conformance-suite.sha to the merge commit.
