"""YAML Conformance Tests.

Discovers and runs all YAML test files bundled in the package.

Run with:
    pytest --pyargs moo_conformance --moo-port=7777
"""

from collections.abc import Callable, Mapping

import pytest

from .admission import (
    CapabilityProbeError,
    admission_bad_identities,
    admission_blocked_identities,
    run_capability_admission,
    write_admission_evidence,
)
from .capability_probes import CapabilityProbes, ProfileFeatures
from .conditions import (
    config_skip_reason,
    keeps_database_across_restart,
    parse_min_version,
    parse_skip_conditions,
)
from .plugin import _skip_declared_yaml_case
from .runner import YamlTestRunner
from .schema import MooTestCase, MooTestSuite, Requirements

MooConfig = Mapping[str, str | None]


def _enforce_requirements(
    requires: Requirements,
    probes: CapabilityProbes,
    profile_features: ProfileFeatures | None,
) -> None:
    """Skip when the server lacks a builtin or feature that a suite or test requires."""
    for builtin in requires.builtins:
        if not probes.has_builtin(builtin):
            pytest.skip(f"Requires builtin: {builtin}")
    for feature in requires.features:
        if not probes.has_feature(feature, profile_features):
            pytest.skip(f"Requires feature: {feature}")


def _enforce_suite_requirements(
    suite: MooTestSuite,
    probes: CapabilityProbes,
    moo_config: MooConfig,
    profile_features: ProfileFeatures | None = None,
) -> None:
    _enforce_requirements(suite.requires, probes, profile_features)
    if suite.requires.min_version is not None:
        required = parse_min_version(suite.requires.min_version)
        if probes.server_version() < required:
            pytest.skip(f"Requires server version >= {suite.requires.min_version}")
    _enforce_suite_config_requirements(suite, moo_config)


def _enforce_suite_config_requirements(suite: MooTestSuite, moo_config: MooConfig) -> None:
    for key in suite.requires.config:
        if moo_config.get(key) is None:
            pytest.skip(config_skip_reason(key))


def _enforce_skip_condition(
    test: MooTestCase, probes: CapabilityProbes, profile_features: ProfileFeatures | None
) -> None:
    if test.skip_if is None:
        return
    for condition in parse_skip_conditions(test.skip_if):
        if probes.has(condition, profile_features) == condition.skip_when_present:
            pytest.skip(condition.skip_reason)


def _enforce_engine_requirements(
    suite: MooTestSuite,
    test: MooTestCase,
    probes: CapabilityProbes,
    moo_config: MooConfig,
    profile_features: ProfileFeatures | None,
) -> None:
    """Skip a test that one engine cannot run."""
    _enforce_suite_requirements(suite, probes, moo_config, profile_features)
    _enforce_skip_condition(test, probes, profile_features)
    _enforce_requirements(test.requires, probes, profile_features)


def _uses_managed_restart(test: MooTestCase) -> bool:
    return any(step.restart_server is not None for step in [*test.steps, *test.cleanup])


def _run_admission_probe(
    probes: CapabilityProbes, profile_features: ProfileFeatures, identity: str
) -> bool:
    if identity in ("admission::option.OUTBOUND_NETWORK", "admission::option.PROMOTE_NUMBERS"):
        return probes.has_option(identity.removeprefix("admission::option."), profile_features)
    if identity in (
        "admission::feature.connectable_listener_port",
        "admission::feature.ephemeral_listen",
    ):
        # Both listener probes use the map-based API. The syntax probe runs
        # through eval(), so mapless engines can report that API as absent.
        return probes.has_feature("maps") and probes.has_feature(
            identity.removeprefix("admission::feature."), profile_features
        )
    raise CapabilityProbeError(f"unknown admission probe identity: {identity}")


@pytest.mark.admission
def test_capability_admission(
    runner: YamlTestRunner,
    profile_metadata_gate: dict[str, object],
    request: pytest.FixtureRequest,
    record_property: Callable[[str, object], None],
) -> None:
    """Record the complete canonical admission inventory before packaged execution."""
    runner.probes.reset()
    if runner.restart_engine is not None:
        runner.restart_engine.probes.reset()
    output_path = request.config.getoption("--admission-evidence-output")
    context = request.config.getoption("--admission-evidence-context")
    if context is None:
        if output_path is not None:
            raise pytest.UsageError(
                "--admission-evidence-output requires --admission-evidence-context"
            )
        context = "same-session"
    record_property("admission_context", context)
    # The validated comparison manifest supplies paired configuration options.
    # Listener capabilities in the receipt come from the managed endpoint.
    options = {
        key: value for key, value in profile_metadata_gate.items() if key.startswith("option.")
    }
    evidence = run_capability_admission(
        lambda identity: _run_admission_probe(runner.probes, options, identity),
        context=context,
    )
    if output_path is not None:
        write_admission_evidence(output_path, evidence)

    bad = admission_bad_identities(evidence)
    blocked = admission_blocked_identities(evidence)
    if bad or blocked:
        details = []
        if bad:
            details.append("failed/error=" + ", ".join(sorted(bad)))
        if blocked:
            details.append("blocked=" + ", ".join(sorted(blocked)))
        pytest.fail("capability admission did not succeed: " + "; ".join(details))


@pytest.mark.conformance
def test_yaml_conformance(
    runner: YamlTestRunner,
    yaml_test_case: tuple[MooTestSuite, MooTestCase],
    moo_config: dict[str, str | None],
    case_profile_features: dict[str, object],
) -> None:
    """Run a single YAML test case.

    Args:
        runner: YamlTestRunner fixture
        yaml_test_case: (suite, test) tuple from parametrization
        moo_config: dict of available config values for requires.config checks
        case_profile_features: declared capabilities for this selection profile
    """
    suite, test = yaml_test_case

    _skip_declared_yaml_case(suite, test)

    # Reject missing harness inputs before changing managed server state.
    _enforce_suite_config_requirements(suite, moo_config)
    runner.prepare_suite_environment(suite)
    _enforce_engine_requirements(suite, test, runner.probes, moo_config, case_profile_features)

    if _uses_managed_restart(test) and moo_config.get("managed_server") is None:
        pytest.skip(config_skip_reason("managed_server"))

    # With --restart-server-command this test continues on a second engine,
    # which must meet the same requirements.
    restart_engine = runner.restart_engine
    if restart_engine is not None and keeps_database_across_restart(test):
        _enforce_engine_requirements(
            suite,
            test,
            restart_engine.probes,
            {**moo_config, "named_log_file": restart_engine.named_log_file},
            restart_engine.profile_features,
        )

    # Run suite setup if not already done
    runner.run_suite_setup(suite)

    # Run the test
    runner.run_test(test)
