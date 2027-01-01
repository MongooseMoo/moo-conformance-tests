"""YAML Conformance Tests.

Discovers and runs all YAML test files bundled in the package.

Run with:
    pytest --pyargs moo_conformance --moo-port=7777
"""

import re
from contextlib import contextmanager
from typing import Any, Iterator

import pytest

from .admission import (
    CapabilityProbeError,
    CapabilityProbeFailure,
    admission_bad_identities,
    admission_blocked_identities,
    resolve_outbound_network,
    run_capability_admission,
    write_admission_evidence,
)
from .conditions import (
    config_skip_reason,
    keeps_database_across_restart,
    parse_min_version,
    parse_skip_conditions,
)
from .features import accepts, split_builtin
from .moo_types import MooError
from .plugin import _skip_declared_yaml_case
from .schema import force_statement_mode

_builtin_cache: dict[str, bool] = {}
_feature_cache: set[str] | None = None
_dynamic_feature_cache: dict[str, bool] = {}
_option_cache: dict[str, bool] = {}
_version_cache: tuple[int, int, int] | None = None


def _probe_failure(capability: str, result) -> CapabilityProbeError:
    detail = result.error_message or result.error or "unsuccessful execution"
    return CapabilityProbeFailure(f"Failed to probe {capability}: {detail}")


def _execute_probe(runner, capability: str, code: str):
    """Execute one admission probe as wizard or fail with probe context."""
    switch_user = getattr(runner.transport, "switch_user", None)
    if not callable(switch_user):
        raise CapabilityProbeError(
            f"Failed to probe {capability}: transport cannot select wizard identity"
        )
    try:
        switch_user("wizard")
        return runner.transport.execute(code)
    except CapabilityProbeError:
        raise
    except Exception as exc:
        raise CapabilityProbeError(f"Failed to probe {capability}: {exc}") from exc


def _fresh_capability_caches() -> list[Any]:
    """Empty values for the five capability caches above, in declaration order."""
    return [{}, None, {}, {}, None]


# Probe results for the --restart-server-command engine, kept apart from the
# --server-command engine's results in the caches above.
_restart_engine_caches: list[Any] = _fresh_capability_caches()


@contextmanager
def _probing_restart_engine() -> Iterator[None]:
    """Make the capability probes read and fill the restart engine's caches."""
    global _builtin_cache, _feature_cache, _dynamic_feature_cache, _option_cache
    global _version_cache, _restart_engine_caches
    primary: list[Any] = [
        _builtin_cache,
        _feature_cache,
        _dynamic_feature_cache,
        _option_cache,
        _version_cache,
    ]
    (_builtin_cache, _feature_cache, _dynamic_feature_cache, _option_cache, _version_cache) = (
        _restart_engine_caches
    )
    try:
        yield
    finally:
        _restart_engine_caches = [
            _builtin_cache,
            _feature_cache,
            _dynamic_feature_cache,
            _option_cache,
            _version_cache,
        ]
        (_builtin_cache, _feature_cache, _dynamic_feature_cache, _option_cache, _version_cache) = (
            primary
        )


def _reset_capability_caches_for_tests() -> None:
    global _feature_cache, _version_cache, _restart_engine_caches
    _builtin_cache.clear()
    _feature_cache = None
    _dynamic_feature_cache.clear()
    _option_cache.clear()
    _version_cache = None
    _restart_engine_caches = _fresh_capability_caches()


def _moo_string_literal(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _has_builtin(runner, builtin: str) -> bool:
    """Whether the server registers a builtin; ``name/N``: and accepts N arguments."""
    if builtin not in _builtin_cache:
        name, count = split_builtin(builtin)
        result = _execute_probe(
            runner,
            f"builtin {name} via function_info()",
            f"return function_info({_moo_string_literal(name)});",
        )
        if result.success:
            # function_info(name) is {name, min args, max args, types}.
            info = result.value
            _builtin_cache[builtin] = count is None or accepts((info[1], info[2]), count)
        elif result.error == MooError.E_INVARG:
            _builtin_cache[builtin] = False
        else:
            raise _probe_failure(f"builtin {name} via function_info()", result)
    return _builtin_cache[builtin]


def _server_features(runner) -> set[str]:
    global _feature_cache
    if _feature_cache is None:
        result = _execute_probe(runner, "server features", 'return server_version("features");')
        if not result.success:
            raise _probe_failure("server features", result)
        if not isinstance(result.value, list) or any(
            not isinstance(feature, str) for feature in result.value
        ):
            raise CapabilityProbeError(
                f"Failed to probe server features: expected a list of strings, got {result.value!r}"
            )
        _feature_cache = set(result.value)
    return _feature_cache


def _has_feature(
    runner,
    feature: str,
    profile_features: dict[str, object] | None = None,
) -> bool:
    profile_key = f"feature.{feature}"
    if feature == "64bit":
        recorded: list[bool] = []
        if profile_features is not None:
            if profile_key in profile_features:
                value = profile_features[profile_key]
                if not isinstance(value, bool):
                    raise CapabilityProbeError(
                        "Failed to probe feature 64bit: profile value must be "
                        f"boolean, got {value!r}"
                    )
                recorded.append(value)
            if "runtime.arch_bits" in profile_features:
                arch_bits = profile_features["runtime.arch_bits"]
                if type(arch_bits) is not int or arch_bits not in (32, 64):
                    raise CapabilityProbeError(
                        "Failed to probe feature 64bit: runtime.arch_bits must be "
                        f"32 or 64, got {arch_bits!r}"
                    )
                recorded.append(arch_bits == 64)
            if "option.ONLY_32_BITS" in profile_features:
                recorded.append(not _has_option(runner, "ONLY_32_BITS", profile_features))
        if recorded:
            if any(value != recorded[0] for value in recorded[1:]):
                raise CapabilityProbeError(
                    "Failed to probe feature 64bit: conflicting architecture profile values"
                )
            return recorded[0]
        return not _has_option(runner, "ONLY_32_BITS", profile_features)
    if profile_features is not None and profile_key in profile_features:
        value = profile_features[profile_key]
        if not isinstance(value, bool):
            raise CapabilityProbeError(
                f"Failed to probe feature {feature}: profile value must be boolean, got {value!r}"
            )
        return value
    if feature == "maps":
        return _dynamic_feature(feature, runner, 'return eval("return [1 -> 2];")[1];')
    if feature == "float_literals_read_back":
        # The engine's choice, visible at run time: 15 digits of 1/3 read back as a
        # different double.
        return _dynamic_feature(
            feature, runner, "return tofloat(toliteral(1.0 / 3.0)) == 1.0 / 3.0;"
        )
    if feature == "connectable_listener_port":
        if not _has_option(runner, "OUTBOUND_NETWORK", profile_features):
            return False
        return _dynamic_feature(
            feature,
            runner,
            """
            available = listeners();
            if (length(available) == 0)
              return 0;
            endif
            port = available[1]["port"];
            conn = open_network_connection("localhost", port);
            boot_player(conn);
            return 1;
        """,
        )
    if feature == "ephemeral_listen":
        return _dynamic_feature(
            feature,
            runner,
            """
            port = listen(player, 0, ["print-messages" -> 1]);
            unlisten(0);
            return 1;
        """,
        )
    if feature in _SERVER_VERSION_FEATURES:
        return feature in _server_features(runner)
    # Features added with the feature vocabulary are decided only by a profile
    # (--profile or a manifest). Without one, the whole suite runs, as before.
    return True


# Feature names resolved through server_version("features") before the
# vocabulary existed; the engines' CI manifests and servers report these.
_SERVER_VERSION_FEATURES = frozenset(
    {
        "fork",
        "forking",
        "tasks",
        "exec_support",
        "command_dispatch",
        "server_options",
        "toastcore_fixture",
        "anonymous",
        "index_extensions",
    }
)


def _dynamic_feature(feature: str, runner, statement: str) -> bool:
    """Probe runtime capabilities that are not advertised by server_version()."""
    if feature not in _dynamic_feature_cache:
        # Database eval verbs may assume expression mode unless the supplied
        # program begins with a statement marker.  The transport supplies the
        # eval shortcut semicolon; this second semicolon is part of the payload
        # and forces the documented multi-statement probe to run to completion.
        result = _execute_probe(
            runner,
            f"feature {feature}",
            force_statement_mode(statement),
        )
        if not result.success:
            raise _probe_failure(f"feature {feature}", result)
        if type(result.value) is not int or result.value not in (0, 1):
            raise CapabilityProbeError(
                f"Failed to probe feature {feature}: expected 0 or 1, got {result.value!r}"
            )
        _dynamic_feature_cache[feature] = result.value == 1
    return _dynamic_feature_cache[feature]


def _snapshot_mutable_capabilities(
    runner, profile_features: dict[str, object] | None = None
) -> None:
    """Resolve state-sensitive admission facts before any case mutates the server."""
    for feature in ("connectable_listener_port", "ephemeral_listen"):
        _has_feature(runner, feature, profile_features)
    _has_option(runner, "PROMOTE_NUMBERS", profile_features)


def _has_option(runner, option: str, profile_features: dict[str, object] | None = None) -> bool:
    profile_key = f"option.{option}"
    if profile_features is not None and profile_key in profile_features:
        value = profile_features[profile_key]
        if not isinstance(value, bool):
            raise CapabilityProbeError(
                f"Failed to probe option {option}: profile value must be boolean, got {value!r}"
            )
        return value

    if option == "PROMOTE_NUMBERS":
        if option not in _option_cache:
            result = _execute_probe(
                runner,
                f"option {option} via numeric equality semantics",
                "return 1 == 1.0;",
            )
            if not result.success:
                raise _probe_failure(f"option {option} via numeric equality semantics", result)
            if type(result.value) is not int or result.value not in (0, 1):
                raise CapabilityProbeError(
                    f"Failed to probe option {option}: expected semantic result 0 or 1, "
                    f"got {result.value!r}"
                )
            _option_cache[option] = result.value == 1
        return _option_cache[option]

    if option not in _option_cache:
        for key in (f"options.{option}", f"options/{option}"):
            result = _execute_probe(
                runner, f"option {option}", f"return server_version({_moo_string_literal(key)});"
            )
            if not result.success:
                if result.error == MooError.E_INVARG:
                    continue
                raise _probe_failure(f"option {option}", result)
            if option == "OUTBOUND_NETWORK":
                _option_cache[option] = resolve_outbound_network(
                    result.value, lambda code: _execute_probe(runner, f"option {option}", code)
                )
            elif result.value == "ON":
                _option_cache[option] = True
            elif result.value in ("OFF", "#-1"):
                _option_cache[option] = False
            else:
                raise CapabilityProbeError(
                    f"Failed to probe option {option}: expected ON, OFF, or #-1, "
                    f"got {result.value!r}"
                )
            break
        else:
            raise CapabilityProbeError(
                f"Failed to probe option {option}: neither supported server_version "
                "option path is available"
            )
    return _option_cache[option]


def _server_version(runner) -> tuple[int, int, int]:
    global _version_cache
    if _version_cache is None:
        result = _execute_probe(runner, "server version", "return server_version();")
        if not result.success:
            raise _probe_failure("server version", result)
        if not isinstance(result.value, str):
            raise CapabilityProbeError(
                f"Failed to probe server version: expected a string, got {result.value!r}"
            )
        match = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:\D|$)", result.value)
        if match is None:
            raise CapabilityProbeError(
                f"Failed to probe server version: unrecognized value {result.value!r}"
            )
        _version_cache = (
            int(match.group(1)),
            int(match.group(2)),
            int(match.group(3)),
        )
    return _version_cache


def _enforce_suite_requirements(
    suite,
    runner,
    moo_config,
    profile_features: dict[str, object] | None = None,
) -> None:
    for builtin in suite.requires.builtins:
        if not _has_builtin(runner, builtin):
            pytest.skip(f"Requires builtin: {builtin}")
    for feature in suite.requires.features:
        if not _has_feature(runner, feature, profile_features):
            pytest.skip(f"Requires feature: {feature}")
    if suite.requires.min_version is not None:
        required = parse_min_version(suite.requires.min_version)
        if _server_version(runner) < required:
            pytest.skip(f"Requires server version >= {suite.requires.min_version}")
    for key in suite.requires.config:
        if moo_config.get(key) is None:
            pytest.skip(config_skip_reason(key))


def _enforce_suite_config_requirements(suite, moo_config) -> None:
    """Reject missing harness inputs before changing managed server state."""
    for key in suite.requires.config:
        if moo_config.get(key) is None:
            pytest.skip(config_skip_reason(key))


def _enforce_skip_condition(test, runner, profile_features) -> None:
    if test.skip_if is None:
        return
    for condition in parse_skip_conditions(test.skip_if):
        if condition.target == "feature":
            present = _has_feature(runner, condition.name, profile_features)
        elif condition.target == "builtin":
            present = _has_builtin(runner, condition.name)
        else:
            present = _has_option(runner, condition.name, profile_features)
        if present == condition.skip_when_present:
            pytest.skip(condition.skip_reason)


def _enforce_test_requirements(test, runner, profile_features) -> None:
    for builtin in test.requires.builtins:
        if not _has_builtin(runner, builtin):
            pytest.skip(f"Requires builtin: {builtin}")
    for feature in test.requires.features:
        if not _has_feature(runner, feature, profile_features):
            pytest.skip(f"Requires feature: {feature}")


def _uses_managed_restart(test) -> bool:
    return any(step.restart_server is not None for step in [*test.steps, *test.cleanup])


def _run_admission_probe(runner, profile_features, identity: str) -> bool:
    if identity == "admission::option.OUTBOUND_NETWORK":
        return _has_option(runner, "OUTBOUND_NETWORK", profile_features)
    if identity in (
        "admission::feature.connectable_listener_port",
        "admission::feature.ephemeral_listen",
    ):
        # Both listener probes use the map-based API. The syntax probe runs
        # through eval(), so mapless engines can report that API as absent.
        return _has_feature(runner, "maps") and _has_feature(
            runner, identity.removeprefix("admission::feature."), profile_features
        )
    if identity == "admission::option.PROMOTE_NUMBERS":
        return _has_option(runner, "PROMOTE_NUMBERS", profile_features)
    raise CapabilityProbeError(f"unknown admission probe identity: {identity}")


@pytest.mark.admission
def test_capability_admission(runner, profile_metadata_gate, request, record_property) -> None:
    """Record the complete canonical admission inventory before packaged execution."""
    _reset_capability_caches_for_tests()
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
        lambda identity: _run_admission_probe(runner, options, identity),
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
def test_yaml_conformance(runner, yaml_test_case, moo_config, case_profile_features):
    """Run a single YAML test case.

    Args:
        runner: YamlTestRunner fixture
        yaml_test_case: (suite, test) tuple from parametrization
        moo_config: dict of available config values for requires.config checks
        case_profile_features: declared capabilities for this selection profile
    """
    suite, test = yaml_test_case

    _skip_declared_yaml_case(suite, test)

    _enforce_suite_config_requirements(suite, moo_config)
    runner.prepare_suite_environment(suite)
    _enforce_suite_requirements(suite, runner, moo_config, case_profile_features)
    _enforce_skip_condition(test, runner, case_profile_features)
    _enforce_test_requirements(test, runner, case_profile_features)

    if _uses_managed_restart(test) and moo_config.get("managed_server") is None:
        pytest.skip(config_skip_reason("managed_server"))

    # With --restart-server-command this test continues on a second engine,
    # which must meet the same requirements.
    restart_engine = getattr(runner, "restart_engine", None)
    if restart_engine is not None and keeps_database_across_restart(test):
        restart_config = {**moo_config, "named_log_file": restart_engine.named_log_file}
        with _probing_restart_engine():
            _enforce_suite_requirements(
                suite, restart_engine, restart_config, restart_engine.profile_features
            )
            _enforce_skip_condition(test, restart_engine, restart_engine.profile_features)
            _enforce_test_requirements(test, restart_engine, restart_engine.profile_features)

    # Run suite setup if not already done
    runner.run_suite_setup(suite)

    # Run the test
    runner.run_test(test)
