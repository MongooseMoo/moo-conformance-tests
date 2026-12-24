"""pytest fixtures and configuration for MOO conformance tests.

This module can be used as a pytest plugin to run conformance tests
against any MOO server.

Provides:
- Command line options (--moo-host, --moo-port)
- Transport fixture (SocketTransport)
- YAML test discovery and parametrization

Usage as pytest plugin:
    # In your conftest.py:
    pytest_plugins = ["moo_conformance.plugin"]

    # Or install the package and it auto-registers via entry point

Usage from command line:
    pytest --pyargs moo_conformance --moo-port=7777
"""

import importlib.resources
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import pytest
import yaml

from .admission import (
    AdmissionEvidenceError,
    admission_bad_identities,
    admission_blocked_identities,
    load_admission_evidence,
)
from .capabilities import CapabilityManager
from .conditions import (
    declared_literal_skip_reason,
    declared_runtime_skip_reasons,
    keeps_database_across_restart,
)
from .features import Profile, load_profile, required_features, unmet_requirements
from .path_confinement import (
    CandidatePathError,
    iter_confined_files,
    require_confined_path,
    resolve_candidate_anchor,
    validate_confined_tree,
)
from .profile_gate import ProfileGateError, load_manifest, validate_manifest_paths
from .runner import YamlTestRunner
from .schema import MooTestCase, MooTestSuite, validate_test_suite
from .server import ManagedServer, ManagedServerLifecycleError
from .transport import MooTransport, SocketTransport

# Global capability manager (session-scoped)
capability_manager = CapabilityManager()


@dataclass
class _AdmissionRuntimeState:
    external_authorized: bool = False
    canonical_setup_passed: bool = False
    canonical_call_passed: bool = False
    canonical_authorized: bool = False

    @property
    def authorized(self) -> bool:
        return self.external_authorized or self.canonical_authorized


def _admission_runtime_state(config) -> _AdmissionRuntimeState:
    state = getattr(config, "_moo_admission_runtime_state", None)
    if state is None:
        state = _AdmissionRuntimeState()
        config._moo_admission_runtime_state = state
    return state


def _is_canonical_admission_item(item) -> bool:
    module = sys.modules.get("moo_conformance.test_conformance")
    return bool(
        module is not None
        and getattr(item, "module", None) is module
        and getattr(item, "obj", None)
        is getattr(module, "test_capability_admission", None)
        and getattr(item, "name", None) == "test_capability_admission"
    )


def _is_packaged_conformance_item(item) -> bool:
    module = sys.modules.get("moo_conformance.test_conformance")
    return bool(
        module is not None
        and getattr(item, "module", None) is module
        and getattr(item, "obj", None)
        is getattr(module, "test_yaml_conformance", None)
    )


def _record_canonical_admission_report(item, report) -> None:
    state = _admission_runtime_state(item.config)
    if report.when == "setup":
        state.canonical_setup_passed = report.passed
    elif report.when == "call":
        state.canonical_call_passed = report.passed
    elif report.when == "teardown" and report.passed:
        state.canonical_authorized = (
            state.canonical_setup_passed and state.canonical_call_passed
        )

    if report.failed or report.skipped:
        item.session.shouldfail = (
            "canonical capability admission did not pass; packaged conformance "
            "was not executed"
        )


def _record_managed_lifecycle_failure(item, call, report) -> None:
    """Stop packaged execution after one root managed-server lifecycle failure."""
    if not report.failed or not _is_packaged_conformance_item(item):
        return
    excinfo = getattr(call, "excinfo", None)
    failure = getattr(excinfo, "value", None)
    if not isinstance(failure, ManagedServerLifecycleError):
        return
    item.session.shouldfail = (
        "managed server lifecycle failed; remaining packaged conformance was not executed: "
        f"{failure}"
    )


def get_tests_dir() -> Path:
    """Get the path to the bundled tests directory.

    Uses importlib.resources to find the _tests directory within the package.
    """
    # Python 3.9+ style
    try:
        files = importlib.resources.files("moo_conformance")
        tests_path = files / "_tests"
        # For traversable resources, we need to get the actual path
        if hasattr(tests_path, "_path"):
            return Path(tests_path._path)
        # Fallback for different resource implementations
        return Path(str(tests_path))
    except (TypeError, AttributeError):
        # Fallback to __file__ based approach
        return Path(__file__).parent / "_tests"


def get_db_path() -> Path:
    """Get the path to the bundled Test.db file."""
    try:
        files = importlib.resources.files("moo_conformance")
        db_path = files / "_db" / "Test.db"
        if hasattr(db_path, "_path"):
            return Path(db_path._path)
        return Path(str(db_path))
    except (TypeError, AttributeError):
        return Path(__file__).parent / "_db" / "Test.db"


def pytest_addoption(parser):
    """Add conformance test command line options."""
    parser.addoption("--moo-host", default="localhost", help="MOO server host (default: localhost)")
    parser.addoption("--moo-port", default=None, type=int, help="MOO server port (default: 7777)")
    parser.addoption(
        "--server-command",
        default=None,
        help=(
            "Shell command to start a MOO server. "
            "Supports {port}, {fixture_ports}, {db}, {manifest}, and {server_dir} placeholders. "
            "When set, the server is started/stopped automatically."
        ),
    )
    parser.addoption(
        "--restart-server-command",
        default=None,
        help=(
            "Shell command that starts the server when a restart_server step keeps "
            "the working database, so a second engine boots from the database the "
            "--server-command engine wrote. Same placeholders as --server-command, "
            "which still starts every launch from a fresh database."
        ),
    )
    parser.addoption(
        "--server-db",
        default=None,
        help="Path to database file for managed server (default: bundled Test.db)",
    )
    parser.addoption(
        "--server-db-dir",
        default=None,
        help="Directory containing canned DB fixtures referenced by suite.server_db",
    )
    parser.addoption(
        "--moo-server-dir",
        default=None,
        help="Path to the MOO server's working directory (auto-detected with --server-command)",
    )
    parser.addoption(
        "--moo-log-file",
        default=None,
        help="Path to the MOO server's log file (auto-detected with --server-command)",
    )
    parser.addoption(
        "--oracle-profile-manifest",
        default=None,
        help="Path to the oracle profile manifest used to gate managed comparisons",
    )
    parser.addoption(
        "--target-profile-manifest",
        default=None,
        help="Path to the target profile manifest (defaults to managed server {manifest})",
    )
    parser.addoption(
        "--moo-login-script-env",
        default=None,
        help=(
            "Environment variable containing newline-separated raw login commands. "
            "When omitted, the harness uses the default connect command for the requested user."
        ),
    )
    parser.addoption(
        "--moo-skip-standard-properties",
        action="store_true",
        help="Skip automatic Test.db standard property initialization on connect.",
    )
    parser.addoption(
        "--moo-suite-path",
        action="append",
        default=[],
        help="Internal packaged-suite path selected by the moo-conformance CLI.",
    )
    parser.addoption(
        "--candidate-root",
        default=None,
        help="Independently supplied checkout root confining all candidate data paths.",
    )
    parser.addoption(
        "--moo-suite-root",
        default=None,
        help="Trusted-controller data root containing candidate YAML suites.",
    )
    parser.addoption(
        "--fail-on-unexpected-skip",
        action="store_true",
        help="Fail any skip not declared by a literal YAML skip field.",
    )
    parser.addoption(
        "--admission-evidence-output",
        default=None,
        help="Write schema-versioned capability-admission evidence to this path.",
    )
    parser.addoption(
        "--admission-evidence-input",
        default=None,
        help="Read successful context-bound admission evidence for a packaged-only run.",
    )
    parser.addoption(
        "--profile",
        default=None,
        help=(
            "Engine profile (packaged name such as toaststunt, or a path). Runs only the "
            "tests whose declared features, builtins and skip_if conditions it meets."
        ),
    )
    parser.addoption(
        "--profile-report",
        default=None,
        help="With --profile, write per-feature results as JSON to this path.",
    )
    parser.addoption(
        "--admission-evidence-context",
        default=None,
        help="Exact candidate/profile context bound to admission evidence.",
    )


def _load_login_script(request) -> list[str] | None:
    env_name = request.config.getoption("--moo-login-script-env")
    if env_name is None:
        return None

    raw = os.environ.get(env_name)
    if raw is None or raw == "":
        raise pytest.UsageError(
            f"--moo-login-script-env={env_name} was provided, but that environment "
            "variable is empty"
        )

    commands = [line.strip() for line in raw.splitlines() if line.strip()]
    if not commands:
        raise pytest.UsageError(
            f"--moo-login-script-env={env_name} did not contain any login commands"
        )
    return commands


@pytest.fixture(scope="session")
def managed_server(request) -> Iterator[ManagedServer | None]:
    """Start a managed MOO server if --server-command is provided."""
    command = request.config.getoption("--server-command")
    if command is None:
        yield None
        return

    # A managed server is not always reachable at localhost: a server the
    # harness launches inside WSL must be dialed at the WSL NAT address when
    # Windows->WSL localhost forwarding is unavailable. The explicit
    # --moo-host value names where to reach the server this command starts.
    host = request.config.getoption("--moo-host")

    port = request.config.getoption("--moo-port")

    db_option = request.config.getoption("--server-db")
    if db_option is not None:
        db_path = Path(db_option)
        if not db_path.exists():
            raise pytest.UsageError(f"Database file not found: {db_path}")
    else:
        db_path = get_db_path()

    candidate_root = request.config.getoption("--candidate-root")
    if candidate_root is not None:
        try:
            db_path = require_confined_path(
                candidate_root,
                db_path,
                label="candidate primary database",
                kind="file",
            )
        except CandidatePathError as exc:
            raise pytest.UsageError(str(exc)) from exc

    server = ManagedServer(
        command,
        db_path,
        port=port,
        host=host,
        restart_command_template=request.config.getoption("--restart-server-command"),
        fixture_port_count=sum(
            1
            for item in request.session.items
            if (case := _yaml_case(item)) is not None
            for step in case[1].steps
            if step.allocate_port is not None and step.allocate_port.reserve_before_start
        ),
    )
    try:
        server.start()
        yield server
    finally:
        server.stop()


@dataclass
class RestartEngine:
    """Capability-probe target for the --restart-server-command engine."""

    transport: MooTransport
    profile_features: dict[str, object]
    named_log_file: str | None


@pytest.fixture(scope="session")
def restart_engine(request, managed_server) -> Iterator[RestartEngine | None]:
    """Run the restart command's engine on its own fresh database for probes.

    A test that restarts on a kept database continues on this engine, so its
    requirements are checked against it before the test starts.
    """
    command = request.config.getoption("--restart-server-command")
    if command is None:
        yield None
        return

    server = ManagedServer(command, managed_server.default_db_path, host=managed_server.host)
    transport = None
    try:
        server.start()
        features: object = None
        oracle_manifest = request.config.getoption("--oracle-profile-manifest")
        if oracle_manifest is not None and server.manifest_path.exists():
            try:
                validate_manifest_paths(oracle_manifest, server.manifest_path)
            except ProfileGateError as exc:
                raise pytest.UsageError(f"--restart-server-command: {exc}") from exc
            features = load_manifest(server.manifest_path).get("features")
        transport = SocketTransport(
            managed_server.host,
            server.port,
            login_script=_load_login_script(request),
            ensure_standard_properties=not request.config.getoption(
                "--moo-skip-standard-properties"
            ),
        )
        transport.connect("wizard")
        yield RestartEngine(
            transport=transport,
            profile_features=features if isinstance(features, dict) else {},
            named_log_file="1" if "{log}" in command else None,
        )
    finally:
        if transport is not None:
            transport.disconnect()
        server.stop()


@pytest.fixture(scope="session", autouse=True)
def profile_metadata_gate(request, managed_server) -> dict[str, object]:
    """Reject invalid profile comparisons before any tests execute."""
    oracle_manifest = request.config.getoption("--oracle-profile-manifest")
    if oracle_manifest is None:
        return {}

    target_manifest = request.config.getoption("--target-profile-manifest")
    if target_manifest is None:
        if managed_server is None:
            raise pytest.UsageError(
                "--target-profile-manifest is required with --oracle-profile-manifest "
                "unless --server-command is managing a target that writes {manifest}"
            )
        target_manifest = managed_server.manifest_path

    try:
        validate_manifest_paths(oracle_manifest, target_manifest)
    except ProfileGateError as exc:
        raise pytest.UsageError(str(exc)) from exc

    features = load_manifest(target_manifest).get("features")
    return features if isinstance(features, dict) else {}


@pytest.fixture(scope="session")
def case_profile_features(request, profile_metadata_gate) -> dict[str, object]:
    """Supply declared capabilities to YAML case requirements."""
    profile = _selected_profile(request.config)
    return profile.manifest_features() if profile is not None else profile_metadata_gate


@pytest.fixture(scope="session")
def moo_server_db_dir(request) -> str | None:
    """Get the directory containing canned DB fixtures, if configured."""
    configured = request.config.getoption("--server-db-dir")
    candidate_root = request.config.getoption("--candidate-root")
    if configured is not None and candidate_root is not None:
        try:
            return str(
                validate_confined_tree(
                    candidate_root,
                    configured,
                    root_label="candidate database fixture root",
                    entry_label="candidate database fixture entry",
                )
            )
        except CandidatePathError as exc:
            raise pytest.UsageError(str(exc)) from exc
    return configured


@pytest.fixture(scope="session")
def moo_server_dir(request, managed_server) -> str | None:
    """Get the MOO server's working directory.

    Priority: explicit --moo-server-dir > auto-detect from managed server.
    """
    explicit = request.config.getoption("--moo-server-dir")
    if explicit is not None:
        return explicit
    if managed_server is not None and managed_server._temp_dir is not None:
        return managed_server._temp_dir
    return None


@pytest.fixture(scope="session")
def moo_log_file(request, managed_server) -> str | None:
    """Get the MOO server's log file path.

    Priority: explicit --moo-log-file > auto-detect from managed server.
    """
    explicit = request.config.getoption("--moo-log-file")
    if explicit is not None:
        return explicit
    if managed_server is not None and managed_server.log_path is not None:
        return managed_server.log_path
    return None


@pytest.fixture(scope="session")
def moo_config(
    moo_server_dir, moo_log_file, moo_server_db_dir, managed_server
) -> dict[str, str | None]:
    """Aggregate config values available for requires.config checks.

    Returns a dict mapping config key names to their values (or None if unavailable).
    """
    return {
        "server_dir": moo_server_dir,
        "log_file": moo_log_file,
        "managed_server": "1" if managed_server is not None else None,
        "server_db_dir": moo_server_db_dir,
        "posix_signals": "1" if os.name == "posix" else None,
        "unprivileged_posix": "1" if os.name == "posix" and os.geteuid() != 0 else None,
        "named_log_file": "1" if managed_server is not None
        and "{log}" in managed_server.command_template else None,
    }


@pytest.fixture(scope="session")
def transport(request, managed_server) -> Iterator[MooTransport]:
    """Create socket transport based on command line options.

    If a managed server is running, uses its port. Otherwise uses
    --moo-host/--moo-port (external server mode).

    Usage in tests:
        def test_something(transport):
            transport.connect()
            result = transport.execute("1 + 1")
    """
    host = request.config.getoption("--moo-host")
    if managed_server is not None:
        port = managed_server.port
    else:
        port = request.config.getoption("--moo-port")
        if port is None:
            port = 7777
    login_script = _load_login_script(request)
    ensure_standard_properties = not request.config.getoption("--moo-skip-standard-properties")
    t = SocketTransport(
        host,
        port,
        login_script=login_script,
        ensure_standard_properties=ensure_standard_properties,
    )
    t.connect("wizard")  # Connect ONCE at session start

    yield t

    # Cleanup
    t.disconnect()


@pytest.fixture(scope="session")
def runner(
    request, transport, moo_log_file, moo_server_dir, managed_server, moo_server_db_dir,
    restart_engine,
) -> YamlTestRunner:
    """Create a test runner with the configured transport."""
    runner = YamlTestRunner(
        transport,
        log_file_path=moo_log_file,
        server_dir=moo_server_dir,
        managed_server=managed_server,
        server_db_dir=moo_server_db_dir,
        candidate_root=request.config.getoption("--candidate-root"),
    )
    runner.restart_engine = restart_engine
    return runner


def discover_yaml_tests(
    test_dir: Path | None = None,
    selected_paths: list[str] | None = None,
    candidate_root: str | Path | None = None,
) -> list[tuple[Path, MooTestSuite, MooTestCase]]:
    """Discover all YAML test files and their test cases.

    Args:
        test_dir: Directory containing YAML tests. If None, uses bundled tests.
        selected_paths: Paths relative to test_dir. If empty, discovers all tests.

    Returns:
        List of (yaml_path, suite, test_case) tuples
    """
    if test_dir is None:
        test_dir = get_tests_dir()

    if candidate_root is not None:
        try:
            test_dir = validate_confined_tree(
                candidate_root,
                test_dir,
                root_label="candidate suite root",
                entry_label="candidate suite entry",
            )
        except CandidatePathError as exc:
            raise pytest.UsageError(str(exc)) from exc

    test_cases: list[tuple[Path, MooTestSuite, MooTestCase]] = []

    if not test_dir.exists():
        return test_cases

    yaml_files: set[Path] = set()
    for selected_path in selected_paths or ["."]:
        candidate = (test_dir / selected_path).resolve()
        try:
            candidate.relative_to(test_dir.resolve())
        except ValueError as exc:
            raise pytest.UsageError(f"Suite path escapes packaged tests: {selected_path}") from exc

        if candidate_root is not None:
            try:
                candidate = require_confined_path(
                    candidate_root,
                    candidate,
                    label="candidate selected suite path",
                )
            except CandidatePathError as exc:
                raise pytest.UsageError(str(exc)) from exc

        if candidate.is_file() and candidate.suffix == ".yaml":
            yaml_files.add(candidate)
        elif candidate.is_dir():
            if candidate_root is None:
                yaml_files.update(candidate.rglob("*.yaml"))
            else:
                try:
                    yaml_files.update(
                        path
                        for path in iter_confined_files(
                            candidate_root,
                            candidate,
                            root_label="candidate selected suite directory",
                            entry_label="candidate suite entry",
                        )
                        if path.suffix == ".yaml"
                    )
                except CandidatePathError as exc:
                    raise pytest.UsageError(str(exc)) from exc
        else:
            raise pytest.UsageError(f"Conformance suite path not found: {selected_path}")

    for yaml_file in sorted(yaml_files):
        try:
            with open(yaml_file, encoding="utf-8") as f:
                data = yaml.safe_load(f)

            if data is None:
                raise ValueError("YAML document is empty")

            suite = validate_test_suite(data)

            for test in suite.tests:
                test_cases.append((yaml_file, suite, test))

        except Exception as exc:
            raise pytest.UsageError(f"Failed to load conformance suite {yaml_file}: {exc}") from exc

    return test_cases


def conformance_case_id(
    yaml_path: Path,
    test: MooTestCase,
    tests_dir: Path | None = None,
) -> str:
    """Build the stable case ID from the full YAML path and expanded test name."""
    if tests_dir is None:
        tests_dir = get_tests_dir()
    try:
        relative_path = yaml_path.resolve().relative_to(tests_dir.resolve())
    except ValueError as exc:
        raise pytest.UsageError(
            f"Conformance suite is outside the configured tests directory: {yaml_path}"
        ) from exc
    return f"{relative_path.as_posix()}::{test.name}"


def pytest_generate_tests(metafunc: Any) -> None:
    """Generate test cases from YAML files.

    This is called by pytest during test collection to create
    parametrized test instances from YAML test definitions.
    """
    if "yaml_test_case" in metafunc.fixturenames:
        selected_paths = metafunc.config.getoption("--moo-suite-path")
        configured_root = metafunc.config.getoption("--moo-suite-root")
        candidate_root = metafunc.config.getoption("--candidate-root")
        if configured_root is not None and candidate_root is None:
            raise pytest.UsageError(
                "--moo-suite-root requires an independently supplied --candidate-root"
            )
        tests_dir = (
            Path(configured_root).resolve()
            if configured_root is not None
            else get_tests_dir()
        )
        if not tests_dir.is_dir():
            raise pytest.UsageError(f"Conformance suite root not found: {tests_dir}")
        test_cases = discover_yaml_tests(
            test_dir=tests_dir,
            selected_paths=selected_paths,
            candidate_root=candidate_root,
        )

        # Create IDs for each test case
        ids: list[str] = []
        params: list[Any] = []

        for yaml_path, suite, test in test_cases:
            ids.append(conformance_case_id(yaml_path, test, tests_dir))
            # Marked here, not in pytest_collection_modifyitems, so -m sees it.
            marks = [pytest.mark.kept_db_restart] if keeps_database_across_restart(test) else []
            params.append(pytest.param((suite, test), marks=marks))

        metafunc.parametrize("yaml_test_case", params, ids=ids)


@pytest.fixture
def yaml_test_case():
    """Placeholder fixture for parametrized YAML test cases.

    The actual value is provided by pytest_generate_tests.
    """
    pass


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(session, config, items):
    """Run admission first, then capability providers before their consumers."""
    profile = _selected_profile(config)
    if profile is not None:
        _deselect_unmet(config, profile, items)

    admission = []
    providers = []
    consumers = []
    normal = []

    for item in items:
        if _is_canonical_admission_item(item):
            admission.append(item)
            continue
        # Get test case from parametrized fixture
        if hasattr(item, "callspec") and "yaml_test_case" in item.callspec.params:
            suite, test = item.callspec.params["yaml_test_case"]

            # Check for provides (test-level or suite-level)
            provides = test.provides or suite.provides
            if provides:
                providers.append(item)
                capability_manager.register_provider(provides, item.nodeid)
                continue

            # Check for assumes (test-level or suite-level)
            assumes = test.assumes or suite.assumes
            if assumes:
                consumers.append(item)
                continue

        normal.append(item)

    packaged = [
        item
        for item in providers + normal + consumers
        if _is_packaged_conformance_item(item)
        or item.get_closest_marker("conformance") is not None
    ]
    if packaged and not admission:
        evidence_path = config.getoption("--admission-evidence-input")
        context = config.getoption("--admission-evidence-context")
        if evidence_path is None or context is None:
            raise pytest.UsageError(
                "selected packaged conformance requires either a selected admission test "
                "in the same session or both --admission-evidence-input and "
                "--admission-evidence-context"
            )
        try:
            evidence = load_admission_evidence(
                evidence_path,
                expected_context=context,
            )
        except AdmissionEvidenceError as exc:
            raise pytest.UsageError(
                f"selected packaged conformance has invalid admission evidence: {exc}"
            ) from exc
        bad = admission_bad_identities(evidence)
        blocked = admission_blocked_identities(evidence)
        if bad or blocked:
            raise pytest.UsageError(
                "selected packaged conformance requires successful admission evidence; "
                f"failed/error={sorted(bad)!r}, blocked={sorted(blocked)!r}"
            )
        _admission_runtime_state(config).external_authorized = True

    items[:] = admission + providers + normal + consumers


def _selected_profile(config) -> Profile | None:
    return getattr(config, "_moo_profile", None)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item, nextitem):
    """Undo a suite's setup after its last test, before another suite starts."""
    runner = getattr(item, "funcargs", {}).get("runner")
    suite = getattr(runner, "started_suite", None)
    if suite is None:
        return
    next_case = _yaml_case(nextitem) if nextitem is not None else None
    if next_case is None or next_case[0].name != suite.name:
        runner.run_suite_teardown(suite)


def _yaml_case(item) -> tuple[MooTestSuite, MooTestCase] | None:
    if hasattr(item, "callspec") and "yaml_test_case" in item.callspec.params:
        return item.callspec.params["yaml_test_case"]
    return None


def _deselect_unmet(config, profile: Profile, items) -> None:
    """Keep exactly the YAML tests whose declared needs the profile meets."""
    kept, deselected = [], []
    excluded: dict[str, list[str]] = {}
    for item in items:
        case = _yaml_case(item)
        unmet = unmet_requirements(profile, *case) if case is not None else []
        if unmet:
            deselected.append(item)
            for reason in unmet:
                excluded.setdefault(reason, []).append(item.nodeid)
        else:
            kept.append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
    items[:] = kept
    config._moo_profile_excluded = excluded
    config._moo_profile_outcomes = {}


def _record_profile_outcome(item, report) -> None:
    outcomes = getattr(item.config, "_moo_profile_outcomes", None)
    case = _yaml_case(item)
    if outcomes is None or case is None:
        return
    if (
        report.when == "call"
        or (report.when == "setup" and not report.passed)
        or (report.when == "teardown" and report.failed)
    ):
        outcomes[item.nodeid] = (required_features(*case), report.outcome)


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    profile = _selected_profile(config)
    outcomes = getattr(config, "_moo_profile_outcomes", None)
    if profile is None or outcomes is None:
        return
    by_feature: dict[str, dict[str, int]] = {}
    for features, outcome in outcomes.values():
        for name in features or ["(no feature)"]:
            counts = by_feature.setdefault(name, {"passed": 0, "failed": 0, "skipped": 0})
            counts[outcome] += 1
    excluded = {k: len(v) for k, v in getattr(config, "_moo_profile_excluded", {}).items()}

    write = terminalreporter.write_line
    terminalreporter.section(f"profile {profile.name}: results by required feature")
    for name in sorted(by_feature):
        c = by_feature[name]
        write(f"{name:28} passed {c['passed']:5}  failed {c['failed']:5}  skipped {c['skipped']:5}")
    if excluded:
        write("")
        write("not run (profile lacks the requirement):")
        for reason in sorted(excluded, key=lambda r: (-excluded[r], r)):
            write(f"  {reason:40} {excluded[reason]:5} tests")

    path = config.getoption("--profile-report")
    if path is not None:
        Path(path).write_text(
            json.dumps(
                {
                    "profile": profile.name,
                    "features": profile.features,
                    "options": profile.options,
                    "results_by_feature": by_feature,
                    "excluded": getattr(config, "_moo_profile_excluded", {}),
                    "outcomes": {k: v[1] for k, v in outcomes.items()},
                },
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    """Skip test if assumed capabilities aren't verified."""
    if (
        (
            _is_packaged_conformance_item(item)
            or item.get_closest_marker("conformance") is not None
        )
        and not _admission_runtime_state(item.config).authorized
    ):
        raise pytest.UsageError(
            "packaged conformance runtime requires successful execution of the exact "
            "canonical admission test in this session or fully validated external evidence"
        )

    if hasattr(item, "callspec") and "yaml_test_case" in item.callspec.params:
        suite, test = item.callspec.params["yaml_test_case"]

        # Get assumes from test or suite
        assumes = test.assumes or suite.assumes
        if assumes:
            can_run, reason = capability_manager.can_run(assumes)
            if not can_run:
                pytest.skip(reason)


def _skip_declared_yaml_case(suite: MooTestSuite, test: MooTestCase) -> None:
    """Skip a declared test or suite while preserving the more specific test reason."""
    reason = declared_literal_skip_reason(suite, test)
    if reason is not None:
        pytest.skip(reason)


@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Track provider test results to update capability states."""
    outcome = yield
    report = outcome.get_result()

    if _is_canonical_admission_item(item):
        _record_canonical_admission_report(item, report)

    _record_managed_lifecycle_failure(item, call, report)

    if item.config.getoption("--fail-on-unexpected-skip"):
        _reject_unexpected_runtime_skip(item, report)

    _record_profile_outcome(item, report)

    if call.when == "call":
        if hasattr(item, "callspec") and "yaml_test_case" in item.callspec.params:
            suite, test = item.callspec.params["yaml_test_case"]

            provides = test.provides or suite.provides
            if provides:
                if report.passed:
                    capability_manager.mark_passed(provides, item.nodeid)
                elif report.failed:
                    capability_manager.mark_failed(provides, item.nodeid)


def _reject_unexpected_runtime_skip(item, report) -> None:
    if not report.skipped:
        return

    test = None
    if hasattr(item, "callspec") and "yaml_test_case" in item.callspec.params:
        suite, test = item.callspec.params["yaml_test_case"]

    if test is not None:
        actual_reason = _reported_runtime_skip_reason(report.longrepr)
        declared_reasons = declared_runtime_skip_reasons(suite, test)
        assumes = getattr(test, "assumes", ()) or getattr(suite, "assumes", ())
        if assumes:
            can_run, assumption_reason = capability_manager.can_run(assumes)
            if not can_run and assumption_reason is not None:
                declared_reasons.add(assumption_reason)
        if actual_reason in declared_reasons:
            return

    report.outcome = "failed"
    report.longrepr = f"Unexpected skip rejected by --fail-on-unexpected-skip: {report.longrepr}"


def _reported_runtime_skip_reason(longrepr) -> str | None:
    """Extract pytest's exact runtime skip reason without substring matching."""
    if isinstance(longrepr, tuple) and len(longrepr) >= 3:
        reason = str(longrepr[2])
    else:
        reason = str(longrepr)
    prefix = "Skipped: "
    return reason[len(prefix) :] if reason.startswith(prefix) else None


class _UnexpectedCollectionSkipPlugin:
    def pytest_collectreport(self, report) -> None:
        if not report.skipped:
            return
        report.outcome = "failed"
        report.longrepr = (
            f"Unexpected collection skip rejected by --fail-on-unexpected-skip: {report.longrepr}"
        )


# Register markers
def pytest_configure(config):
    """Register custom markers."""
    if (
        config.getoption("--restart-server-command") is not None
        and config.getoption("--server-command") is None
    ):
        raise pytest.UsageError("--restart-server-command requires --server-command")
    profile_name = config.getoption("--profile")
    if profile_name is not None:
        if config.getoption("--oracle-profile-manifest") is not None:
            raise pytest.UsageError("--profile replaces --oracle-profile-manifest; pass one")
        try:
            config._moo_profile = load_profile(profile_name)
        except ValueError as exc:
            raise pytest.UsageError(str(exc)) from exc
    elif config.getoption("--profile-report") is not None:
        raise pytest.UsageError("--profile-report requires --profile")
    candidate_root = config.getoption("--candidate-root")
    configured_suite = config.getoption("--moo-suite-root")
    if configured_suite is not None and candidate_root is None:
        raise pytest.UsageError(
            "--moo-suite-root requires an independently supplied --candidate-root"
        )
    if candidate_root is not None:
        try:
            anchor = resolve_candidate_anchor(candidate_root)
            validate_confined_tree(
                anchor,
                configured_suite if configured_suite is not None else get_tests_dir(),
                root_label="candidate suite root",
                entry_label="candidate suite entry",
            )
            require_confined_path(
                anchor,
                config.getoption("--server-db") or get_db_path(),
                label="candidate primary database",
                kind="file",
            )
            configured_db_dir = config.getoption("--server-db-dir")
            if configured_db_dir is not None:
                validate_confined_tree(
                    anchor,
                    configured_db_dir,
                    root_label="candidate database fixture root",
                    entry_label="candidate database fixture entry",
                )
        except CandidatePathError as exc:
            raise pytest.UsageError(str(exc)) from exc
    config.addinivalue_line("markers", "conformance: mark test as a MOO conformance test")
    config.addinivalue_line("markers", "admission: mark the canonical capability-admission phase")
    config.addinivalue_line(
        "markers",
        "kept_db_restart: YAML test with a restart_server step that keeps the working database",
    )
    if config.getoption("--fail-on-unexpected-skip"):
        config.pluginmanager.register(
            _UnexpectedCollectionSkipPlugin(),
            "moo-conformance-unexpected-collection-skip",
        )
