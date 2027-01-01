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

from __future__ import annotations

import json
import os
import sys
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import yaml

from .admission import (
    AdmissionEvidenceError,
    admission_bad_identities,
    admission_blocked_identities,
    load_admission_evidence,
)
from .capabilities import CapabilityManager
from .capability_probes import RestartEngine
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


@dataclass
class _ProfileRun:
    """A --profile selection: which tests it left out, and how the others ended."""

    profile: Profile
    # Unmet requirement -> IDs of the tests that declare it.
    excluded: dict[str, list[str]] = field(default_factory=dict)
    # Test ID -> (its required features, its outcome).
    outcomes: dict[str, tuple[list[str], str]] = field(default_factory=dict)


_ADMISSION_STATE = pytest.StashKey[_AdmissionRuntimeState]()
_PROFILE_RUN = pytest.StashKey[_ProfileRun]()


@contextmanager
def _as_usage_error(error: type[Exception], prefix: str = "") -> Iterator[None]:
    """Report a rejected option or data path as a pytest usage error."""
    try:
        yield
    except error as exc:
        raise pytest.UsageError(f"{prefix}{exc}") from exc


def _admission_runtime_state(config: pytest.Config) -> _AdmissionRuntimeState:
    return config.stash.setdefault(_ADMISSION_STATE, _AdmissionRuntimeState())


def _is_harness_test(item: pytest.Item, name: str) -> bool:
    """Whether an item runs the named function of this package's test_conformance."""
    module = sys.modules.get("moo_conformance.test_conformance")
    return (
        module is not None
        and getattr(item, "module", None) is module
        and getattr(item, "obj", None) is getattr(module, name, None)
    )


def _is_canonical_admission_item(item: pytest.Item) -> bool:
    name = "test_capability_admission"
    return _is_harness_test(item, name) and item.name == name


def _is_packaged_conformance_item(item: pytest.Item) -> bool:
    return _is_harness_test(item, "test_yaml_conformance")


def _requires_admission(item: pytest.Item) -> bool:
    return _is_packaged_conformance_item(item) or item.get_closest_marker("conformance") is not None


def _record_canonical_admission_report(item: pytest.Item, report: pytest.TestReport) -> None:
    state = _admission_runtime_state(item.config)
    if report.when == "setup":
        state.canonical_setup_passed = report.passed
    elif report.when == "call":
        state.canonical_call_passed = report.passed
    elif report.when == "teardown" and report.passed:
        state.canonical_authorized = state.canonical_setup_passed and state.canonical_call_passed

    if report.failed or report.skipped:
        item.session.shouldfail = (
            "canonical capability admission did not pass; packaged conformance was not executed"
        )


def _record_managed_lifecycle_failure(
    item: pytest.Item, call: pytest.CallInfo[None], report: pytest.TestReport
) -> None:
    """Stop packaged execution after one root managed-server lifecycle failure."""
    if not report.failed or not _is_packaged_conformance_item(item):
        return
    failure = call.excinfo.value if call.excinfo is not None else None
    if not isinstance(failure, ManagedServerLifecycleError):
        return
    item.session.shouldfail = (
        "managed server lifecycle failed; remaining packaged conformance was not executed: "
        f"{failure}"
    )


def get_tests_dir() -> Path:
    """Get the path to the bundled tests directory."""
    return Path(__file__).parent / "_tests"


def get_db_path() -> Path:
    """Get the path to the bundled Test.db file."""
    return Path(__file__).parent / "_db" / "Test.db"


def pytest_addoption(parser: pytest.Parser) -> None:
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


def _load_login_script(config: pytest.Config) -> list[str] | None:
    env_name = config.getoption("--moo-login-script-env")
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
def managed_server(request: pytest.FixtureRequest) -> Iterator[ManagedServer | None]:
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
        with _as_usage_error(CandidatePathError):
            db_path = require_confined_path(
                candidate_root,
                db_path,
                label="candidate primary database",
                kind="file",
            )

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


def _socket_transport(config: pytest.Config, host: str, port: int) -> MooTransport:
    return SocketTransport(
        host,
        port,
        login_script=_load_login_script(config),
        ensure_standard_properties=not config.getoption("--moo-skip-standard-properties"),
    )


@pytest.fixture(scope="session")
def restart_engine(
    request: pytest.FixtureRequest, managed_server: ManagedServer | None
) -> Iterator[RestartEngine | None]:
    """Run the restart command's engine on its own fresh database for probes.

    A test that restarts on a kept database continues on this engine, so its
    requirements are checked against it before the test starts.
    """
    command = request.config.getoption("--restart-server-command")
    if command is None or managed_server is None:
        yield None
        return

    server = ManagedServer(command, managed_server.default_db_path, host=managed_server.host)
    transport: MooTransport | None = None
    try:
        server.start()
        features: object = None
        oracle_manifest = request.config.getoption("--oracle-profile-manifest")
        if oracle_manifest is not None and server.manifest_path.exists():
            with _as_usage_error(ProfileGateError, "--restart-server-command: "):
                validate_manifest_paths(oracle_manifest, server.manifest_path)
            features = load_manifest(server.manifest_path).get("features")
        transport = _socket_transport(request.config, managed_server.host, server.port)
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
def profile_metadata_gate(
    request: pytest.FixtureRequest, managed_server: ManagedServer | None
) -> dict[str, object]:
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

    with _as_usage_error(ProfileGateError):
        validate_manifest_paths(oracle_manifest, target_manifest)

    features = load_manifest(target_manifest).get("features")
    return features if isinstance(features, dict) else {}


@pytest.fixture(scope="session")
def case_profile_features(
    request: pytest.FixtureRequest, profile_metadata_gate: dict[str, object]
) -> dict[str, object]:
    """Supply declared capabilities to YAML case requirements."""
    run = request.config.stash.get(_PROFILE_RUN, None)
    return run.profile.manifest_features() if run is not None else profile_metadata_gate


@pytest.fixture(scope="session")
def moo_server_db_dir(request: pytest.FixtureRequest) -> str | None:
    """Get the directory containing canned DB fixtures, if configured."""
    configured: str | None = request.config.getoption("--server-db-dir")
    candidate_root = request.config.getoption("--candidate-root")
    if configured is None or candidate_root is None:
        return configured
    with _as_usage_error(CandidatePathError):
        return str(
            validate_confined_tree(
                candidate_root,
                configured,
                root_label="candidate database fixture root",
                entry_label="candidate database fixture entry",
            )
        )


@pytest.fixture(scope="session")
def moo_server_dir(
    request: pytest.FixtureRequest, managed_server: ManagedServer | None
) -> str | None:
    """Get the MOO server's working directory.

    Priority: explicit --moo-server-dir > auto-detect from managed server.
    """
    explicit: str | None = request.config.getoption("--moo-server-dir")
    if explicit is not None:
        return explicit
    if managed_server is not None and managed_server._temp_dir is not None:
        return managed_server._temp_dir
    return None


@pytest.fixture(scope="session")
def moo_log_file(
    request: pytest.FixtureRequest, managed_server: ManagedServer | None
) -> str | None:
    """Get the MOO server's log file path.

    Priority: explicit --moo-log-file > auto-detect from managed server.
    """
    explicit: str | None = request.config.getoption("--moo-log-file")
    if explicit is not None:
        return explicit
    if managed_server is not None and managed_server.log_path is not None:
        return managed_server.log_path
    return None


def _is_unprivileged_posix() -> bool:
    return sys.platform != "win32" and os.name == "posix" and os.geteuid() != 0


@pytest.fixture(scope="session")
def moo_config(
    moo_server_dir: str | None,
    moo_log_file: str | None,
    moo_server_db_dir: str | None,
    managed_server: ManagedServer | None,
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
        "unprivileged_posix": "1" if _is_unprivileged_posix() else None,
        "named_log_file": "1"
        if managed_server is not None and "{log}" in managed_server.command_template
        else None,
    }


@pytest.fixture(scope="session")
def transport(
    request: pytest.FixtureRequest, managed_server: ManagedServer | None
) -> Iterator[MooTransport]:
    """Create socket transport based on command line options.

    If a managed server is running, uses its port. Otherwise uses
    --moo-host/--moo-port (external server mode).

    Usage in tests:
        def test_something(transport):
            transport.connect()
            result = transport.execute("1 + 1")
    """
    config = request.config
    if managed_server is not None:
        port = managed_server.port
    else:
        explicit_port = config.getoption("--moo-port")
        port = 7777 if explicit_port is None else explicit_port
    transport = _socket_transport(config, config.getoption("--moo-host"), port)
    transport.connect("wizard")  # Connect ONCE at session start

    yield transport

    transport.disconnect()


@pytest.fixture(scope="session")
def runner(
    request: pytest.FixtureRequest,
    transport: MooTransport,
    moo_log_file: str | None,
    moo_server_dir: str | None,
    managed_server: ManagedServer | None,
    moo_server_db_dir: str | None,
    restart_engine: RestartEngine | None,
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
        with _as_usage_error(CandidatePathError):
            test_dir = validate_confined_tree(
                candidate_root,
                test_dir,
                root_label="candidate suite root",
                entry_label="candidate suite entry",
            )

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
            with _as_usage_error(CandidatePathError):
                candidate = require_confined_path(
                    candidate_root,
                    candidate,
                    label="candidate selected suite path",
                )

        if candidate.is_file() and candidate.suffix == ".yaml":
            yaml_files.add(candidate)
        elif candidate.is_dir():
            if candidate_root is None:
                yaml_files.update(candidate.rglob("*.yaml"))
            else:
                with _as_usage_error(CandidatePathError):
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


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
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
            Path(configured_root).resolve() if configured_root is not None else get_tests_dir()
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
def yaml_test_case() -> None:
    """Placeholder fixture for parametrized YAML test cases.

    The actual value is provided by pytest_generate_tests.
    """


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Run admission first, then capability providers before their consumers."""
    run = config.stash.get(_PROFILE_RUN, None)
    if run is not None:
        _deselect_unmet(config, run, items)

    admission: list[pytest.Item] = []
    providers: list[pytest.Item] = []
    consumers: list[pytest.Item] = []
    normal: list[pytest.Item] = []
    for item in items:
        if _is_canonical_admission_item(item):
            admission.append(item)
        elif (provides := _provides(item)) is not None:
            providers.append(item)
            capability_manager.register_provider(provides, item.nodeid)
        elif _assumes(item):
            consumers.append(item)
        else:
            normal.append(item)

    packaged = any(map(_requires_admission, items))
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


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item, nextitem: pytest.Item | None) -> None:
    """Undo a suite's setup after its last test, before another suite starts."""
    runner = getattr(item, "funcargs", {}).get("runner")
    suite = getattr(runner, "started_suite", None)
    if runner is None or suite is None:
        return
    next_case = _yaml_case(nextitem) if nextitem is not None else None
    if next_case is None or next_case[0].name != suite.name:
        runner.run_suite_teardown(suite)


def _yaml_case(item: pytest.Item) -> tuple[MooTestSuite, MooTestCase] | None:
    """The suite and test a parametrized item runs, or None for any other item."""
    callspec = getattr(item, "callspec", None)
    case: tuple[MooTestSuite, MooTestCase] | None = (
        callspec.params.get("yaml_test_case") if callspec is not None else None
    )
    return case


def _provides(item: pytest.Item) -> str | None:
    """The capability an item verifies, declared by its test or its suite."""
    case = _yaml_case(item)
    return (case[1].provides or case[0].provides or None) if case is not None else None


def _assumes(item: pytest.Item) -> list[str]:
    """The capabilities an item depends on, declared by its test or its suite."""
    case = _yaml_case(item)
    return (case[1].assumes or case[0].assumes) if case is not None else []


def _deselect_unmet(config: pytest.Config, run: _ProfileRun, items: list[pytest.Item]) -> None:
    """Keep exactly the YAML tests whose declared needs the profile meets."""
    kept: list[pytest.Item] = []
    deselected: list[pytest.Item] = []
    for item in items:
        case = _yaml_case(item)
        unmet = unmet_requirements(run.profile, *case) if case is not None else []
        (deselected if unmet else kept).append(item)
        for reason in unmet:
            run.excluded.setdefault(reason, []).append(item.nodeid)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
    items[:] = kept


def _record_profile_outcome(item: pytest.Item, report: pytest.TestReport) -> None:
    run = item.config.stash.get(_PROFILE_RUN, None)
    case = _yaml_case(item)
    if run is None or case is None:
        return
    if (
        report.when == "call"
        or (report.when == "setup" and not report.passed)
        or (report.when == "teardown" and report.failed)
    ):
        run.outcomes[item.nodeid] = (required_features(*case), report.outcome)


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    run = config.stash.get(_PROFILE_RUN, None)
    if run is None:
        return
    profile = run.profile
    by_feature: dict[str, dict[str, int]] = {}
    for features, outcome in run.outcomes.values():
        for name in features or ["(no feature)"]:
            counts = by_feature.setdefault(name, {"passed": 0, "failed": 0, "skipped": 0})
            counts[outcome] += 1
    excluded = {reason: len(nodes) for reason, nodes in run.excluded.items()}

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
                    "excluded": run.excluded,
                    "outcomes": {k: v[1] for k, v in run.outcomes.items()},
                },
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    """Skip test if assumed capabilities aren't verified."""
    if _requires_admission(item) and not _admission_runtime_state(item.config).authorized:
        raise pytest.UsageError(
            "packaged conformance runtime requires successful execution of the exact "
            "canonical admission test in this session or fully validated external evidence"
        )

    _, reason = capability_manager.can_run(_assumes(item))
    if reason is not None:
        pytest.skip(reason)


def _skip_declared_yaml_case(suite: MooTestSuite, test: MooTestCase) -> None:
    """Skip a declared test or suite while preserving the more specific test reason."""
    reason = declared_literal_skip_reason(suite, test)
    if reason is not None:
        pytest.skip(reason)


@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, Any, None]:
    """Track provider test results to update capability states."""
    outcome = yield
    report: pytest.TestReport = outcome.get_result()

    if _is_canonical_admission_item(item):
        _record_canonical_admission_report(item, report)

    _record_managed_lifecycle_failure(item, call, report)

    if item.config.getoption("--fail-on-unexpected-skip"):
        _reject_unexpected_runtime_skip(item, report)

    _record_profile_outcome(item, report)

    provides = _provides(item)
    if call.when == "call" and provides is not None:
        if report.passed:
            capability_manager.mark_passed(provides, item.nodeid)
        elif report.failed:
            capability_manager.mark_failed(provides, item.nodeid)


def _reject_unexpected_runtime_skip(item: pytest.Item, report: pytest.TestReport) -> None:
    if not report.skipped:
        return
    case = _yaml_case(item)
    if case is not None:
        allowed = declared_runtime_skip_reasons(*case)
        _, assumption_reason = capability_manager.can_run(_assumes(item))
        if assumption_reason is not None:
            allowed.add(assumption_reason)
        if _reported_runtime_skip_reason(report.longrepr) in allowed:
            return

    report.outcome = "failed"
    report.longrepr = f"Unexpected skip rejected by --fail-on-unexpected-skip: {report.longrepr}"


def _reported_runtime_skip_reason(longrepr: object) -> str | None:
    """Extract pytest's exact runtime skip reason without substring matching."""
    if isinstance(longrepr, tuple) and len(longrepr) >= 3:
        reason = str(longrepr[2])
    else:
        reason = str(longrepr)
    prefix = "Skipped: "
    return reason[len(prefix) :] if reason.startswith(prefix) else None


class _UnexpectedCollectionSkipPlugin:
    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if not report.skipped:
            return
        report.outcome = "failed"
        report.longrepr = (
            f"Unexpected collection skip rejected by --fail-on-unexpected-skip: {report.longrepr}"
        )


def pytest_configure(config: pytest.Config) -> None:
    """Reject invalid option combinations and register the custom markers."""
    if (
        config.getoption("--restart-server-command") is not None
        and config.getoption("--server-command") is None
    ):
        raise pytest.UsageError("--restart-server-command requires --server-command")
    profile_name = config.getoption("--profile")
    if profile_name is not None:
        if config.getoption("--oracle-profile-manifest") is not None:
            raise pytest.UsageError("--profile replaces --oracle-profile-manifest; pass one")
        with _as_usage_error(ValueError):
            config.stash[_PROFILE_RUN] = _ProfileRun(load_profile(profile_name))
    elif config.getoption("--profile-report") is not None:
        raise pytest.UsageError("--profile-report requires --profile")
    candidate_root = config.getoption("--candidate-root")
    configured_suite = config.getoption("--moo-suite-root")
    if configured_suite is not None and candidate_root is None:
        raise pytest.UsageError(
            "--moo-suite-root requires an independently supplied --candidate-root"
        )
    if candidate_root is not None:
        with _as_usage_error(CandidatePathError):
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
