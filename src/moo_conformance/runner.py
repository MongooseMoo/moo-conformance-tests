"""Test execution engine for YAML conformance tests.

Executes test cases defined in YAML format against a MOO transport.
"""

import os
import re
import stat
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .moo_types import MooError
from .path_confinement import require_confined_path
from .schema import (
    Expectation,
    FileAssertion,
    LogAssertion,
    MooTestCase,
    MooTestSuite,
    SuspendedTaskAssertion,
    TestStep,
    WaitForServerExit,
    WriteFile,
    force_statement_mode,
)
from .server import (
    FileSnapshotSignature,
    ManagedServer,
    ManagedServerLifecycleError,
    RestartCommandError,
    file_snapshot_signature,
    find_free_port,
    normalize_process_termination,
    snapshot_regular_files,
)
from .transport import ExecutionResult, MooTransport, TestConnection

# Pause between checks while a step waits for an event (poll_ms, assert_log timeout_ms).
POLL_INTERVAL = 0.05


class AssertionError(Exception):
    """Test assertion failed."""

    pass


def _is_link_or_reparse(info: os.stat_result) -> bool:
    attributes = getattr(info, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & reparse_flag)


def _parse_db_var(lines: list[str], index: int) -> tuple[object, int]:
    """Parse one Toast database value from newline-delimited storage."""
    if index >= len(lines) or re.fullmatch(r"-?\d+", lines[index]) is None:
        raise ValueError("missing database value type")
    value_type = int(lines[index])
    index += 1

    def integer() -> int:
        nonlocal index
        if index >= len(lines) or re.fullmatch(r"-?\d+", lines[index]) is None:
            raise ValueError("missing integer payload")
        value = int(lines[index])
        index += 1
        return value

    if value_type in {0, 1, 3, 7, 8, 14}:
        return integer(), index
    if value_type == 2:
        if index >= len(lines):
            raise ValueError("missing string payload")
        string_value = lines[index]
        return string_value, index + 1
    if value_type in {5, 6}:
        return None, index
    if value_type == 9:
        if index >= len(lines):
            raise ValueError("missing float payload")
        try:
            float_value = float(lines[index])
        except ValueError as exc:
            raise ValueError("invalid float payload") from exc
        return float_value, index + 1
    if value_type == 4:
        length = integer()
        values = []
        for _ in range(length):
            item, index = _parse_db_var(lines, index)
            values.append(item)
        return {"type": "list", "items": values}, index
    if value_type == 10:
        length = integer()
        pairs = []
        for _ in range(length):
            key, index = _parse_db_var(lines, index)
            map_value, index = _parse_db_var(lines, index)
            pairs.append((key, map_value))
        return {"type": "map", "pairs": pairs}, index
    if value_type == 12:
        return {"type": "anonymous", "object": integer()}, index
    if value_type == 13:
        if index >= len(lines):
            raise ValueError("missing WAIF payload")
        marker = re.fullmatch(r"([cr]) (\d+)", lines[index])
        if marker is None:
            raise ValueError("invalid WAIF marker")
        index += 1
        if marker.group(1) == "r":
            if index >= len(lines) or lines[index] != ".":
                raise ValueError("unterminated WAIF reference")
            return {"type": "waif_reference", "index": int(marker.group(2))}, index + 1
        waif_class = integer()
        waif_owner = integer()
        integer()  # property-definition count; serialized values are -1 terminated
        while True:
            property_index = integer()
            if property_index == -1:
                break
            _, index = _parse_db_var(lines, index)
        if index >= len(lines) or lines[index] != ".":
            raise ValueError("unterminated WAIF creation")
        return {
            "type": "waif",
            "class": waif_class,
            "owner": waif_owner,
        }, index + 1
    raise ValueError(f"unsupported database value type {value_type}")


def _parse_suspended_task_state(content: str) -> tuple[object, dict[int, int]]:
    """Return the one suspended activation's ``state`` value and object owners."""
    lines = content.splitlines()
    first_object = next(
        (index for index, line in enumerate(lines) if re.fullmatch(r"#\d+", line)),
        len(lines),
    )
    headers = [
        (index, int(match.group(1)))
        for index, line in enumerate(lines[:first_object])
        if (match := re.fullmatch(r"(\d+) suspended tasks", line)) is not None
    ]
    if len(headers) != 1 or headers[0][1] != 1:
        raise ValueError("expected exactly one suspended task section")
    section_start = headers[0][0] + 1
    section_end = next(
        (
            index
            for index in range(section_start, first_object)
            if re.fullmatch(r"\d+ interrupted tasks", lines[index]) is not None
        ),
        None,
    )
    if section_end is None:
        raise ValueError("suspended task section has no structural end")
    section = lines[section_start:section_end]

    state_values: list[object] = []
    for marker_index, line in enumerate(section):
        marker = re.fullmatch(r"(\d+) variables", line)
        if marker is None:
            continue
        cursor = marker_index + 1
        variables: dict[str, object] = {}
        try:
            for _ in range(int(marker.group(1))):
                if cursor >= len(section):
                    raise ValueError("truncated activation variables")
                name = section[cursor]
                cursor += 1
                value, cursor = _parse_db_var(section, cursor)
                variables[name] = value
        except ValueError:
            continue
        if cursor >= len(section) or re.fullmatch(
            r"\d+ rt_stack slots in use", section[cursor]
        ) is None:
            continue
        if "state" in variables:
            state_values.append(variables["state"])
    if len(state_values) != 1:
        raise ValueError("expected state in exactly one suspended activation")

    owners: dict[int, int] = {}
    for index in range(first_object, len(lines)):
        object_match = re.fullmatch(r"#(\d+)", lines[index])
        if object_match is None or index + 3 >= len(lines):
            continue
        if re.fullmatch(r"-?\d+", lines[index + 2]) is None:
            continue
        if re.fullmatch(r"-?\d+", lines[index + 3]) is None:
            continue
        owners[int(object_match.group(1))] = int(lines[index + 3])
    return state_values[0], owners


class YamlTestRunner:
    """Executes YAML-defined test cases."""

    def __init__(
        self,
        transport: MooTransport,
        log_file_path: str | None = None,
        server_dir: str | None = None,
        managed_server: ManagedServer | None = None,
        server_db_dir: str | None = None,
        candidate_root: str | None = None,
    ):
        self.transport = transport
        self.log_file_path = log_file_path
        self.server_dir = server_dir
        self.managed_server = managed_server
        self.server_db_dir = server_db_dir
        self.candidate_root = candidate_root
        self._suites_setup_done: set[str] = set()
        # The suite whose tests are running, until its teardown.
        self.started_suite: MooTestSuite | None = None
        self._log_offset: int = 0
        self._file_boundary: dict[str, FileSnapshotSignature] = {}
        self._process_log_boundary_pending = managed_server is not None
        self._server_exited = False
        self._active_server_db_path: Path | None = None
        # Capability probe target for the --restart-server-command engine.
        self.restart_engine: Any = None

    def run_suite_setup(self, suite: MooTestSuite) -> None:
        """Run suite-level setup.

        Note: Setup errors are NOT fatal, matching Ruby test framework behavior.
        This is because setup code may include add_property calls that fail
        if properties already exist (E_INVARG), but that's OK - we just
        want to ensure properties exist with correct values.
        """
        self.prepare_suite_environment(suite)
        self.started_suite = suite
        if suite.setup and suite.name not in self._suites_setup_done:
            # Switch user for suite setup if permission specified
            if suite.setup.permission:
                self._ensure_transport_connected()
                self.transport.switch_user(suite.setup.permission)
            # Execute setup code as individual statements to match Ruby behavior
            # Ruby calls evaluate() separately for each statement, ignoring errors
            code = (
                suite.setup.code
                if isinstance(suite.setup.code, str)
                else "\n".join(suite.setup.code)
            )
            if code.strip():
                # Split into individual statements and execute each separately
                # This matches Ruby's evaluate() calls which ignore errors
                for stmt in code.strip().split("\n"):
                    stmt = stmt.strip()
                    if stmt:
                        # Execute statement (errors ignored to match Ruby behavior)
                        self._ensure_transport_connected()
                        self.transport.execute(stmt)
            self._suites_setup_done.add(suite.name)

    def prepare_suite_environment(self, suite: MooTestSuite) -> None:
        """Select and connect to the suite database before admission probes."""
        self._ensure_suite_server_db(suite)
        if self.managed_server is not None and self._suite_requires_transport(suite):
            self._ensure_transport_connected()

    def _ensure_transport_connected(self) -> None:
        """Reconnect the transport if it was disconnected by a server restart."""
        if self._server_exited:
            raise AssertionError(
                "Managed server exited naturally; a fresh managed launch is required"
            )
        if getattr(self.transport, "sock", None) is None:
            current_user = getattr(self.transport, "current_user", "programmer")
            self.transport.connect(current_user)

    def _resolve_suite_server_db(self, suite: MooTestSuite) -> Path | None:
        """Resolve the database file a suite wants the managed server to use."""
        if self.managed_server is None:
            return None

        if suite.server_db is None:
            default_db = Path(self.managed_server.default_db_path)
            if self.candidate_root is not None:
                return require_confined_path(
                    self.candidate_root,
                    default_db,
                    label="managed primary database",
                    kind="file",
                )
            return default_db

        server_db = Path(suite.server_db)
        if self.server_db_dir is not None:
            fixture_root = Path(self.server_db_dir).resolve()
            if self.candidate_root is not None:
                fixture_root = require_confined_path(
                    self.candidate_root,
                    fixture_root,
                    label="candidate database fixture root",
                    kind="directory",
                )
            server_db = (
                server_db.resolve()
                if server_db.is_absolute()
                else (fixture_root / server_db).resolve()
            )
            try:
                server_db.relative_to(fixture_root)
            except ValueError as exc:
                raise ValueError(
                    f"Suite server_db escapes the configured fixture directory: {suite.server_db}"
                ) from exc

        resolved = Path(os.path.realpath(server_db))
        if self.candidate_root is not None:
            resolved = require_confined_path(
                self.candidate_root,
                resolved,
                label="suite database candidate anchor",
                kind="file",
            )
        if not resolved.is_file():
            raise ManagedServerLifecycleError(
                f"Suite database fixture does not exist or is not a file: {resolved}"
            )
        return resolved

    def _suite_requires_transport(self, suite: MooTestSuite) -> bool:
        """Check whether any test in the suite needs a live transport connection."""

        def step_needs_transport(step: TestStep) -> bool:
            return any(
                [
                    step.run is not None,
                    step.command is not None,
                    step.verb_setup is not None,
                    step.new_connection is not None,
                    step.send is not None,
                    step.restart_server is not None,
                ]
            )

        if suite.setup is not None or suite.teardown is not None:
            return True
        if suite.requires.builtins or suite.requires.min_version is not None:
            return True

        for test in suite.tests:
            if test.code is not None or test.statement is not None or test.verb is not None:
                return True
            if any(step_needs_transport(step) for step in test.steps):
                return True
            if any(step_needs_transport(step) for step in test.cleanup):
                return True

        return False

    def _test_requires_transport(self, test: MooTestCase) -> bool:
        """Check whether a test will use the transport or require a login."""
        if test.code is not None or test.statement is not None or test.verb is not None:
            return True
        if any(
            step.run is not None
            or step.command is not None
            or step.verb_setup is not None
            or step.new_connection is not None
            or step.send is not None
            or step.restart_server is not None
            for step in test.steps
        ):
            return True
        if any(
            step.run is not None
            or step.command is not None
            or step.verb_setup is not None
            or step.new_connection is not None
            or step.send is not None
            or step.restart_server is not None
            for step in test.cleanup
        ):
            return True
        return False

    def _ensure_suite_server_db(self, suite: MooTestSuite) -> None:
        """Switch the managed server to the suite's requested database if needed."""
        if self.managed_server is None:
            if suite.server_db is not None:
                raise AssertionError(
                    f"Test suite '{suite.name}' uses server_db but no managed server is configured "
                    f"(use --server-command)"
                )
            return

        desired_db = self._resolve_suite_server_db(suite)
        if desired_db is None:
            return

        needs_transport = self._suite_requires_transport(suite)

        # With --restart-server-command, a kept-database restart left the other
        # engine running (or it failed to start). Every test begins on the
        # --server-command engine with a fresh database, where no suite setup
        # has run yet.
        leave_restart_command = self.managed_server.on_restart_command is True
        if leave_restart_command:
            self._suites_setup_done.clear()

        if self._server_exited:
            current_user = getattr(self.transport, "current_user", "programmer")
            self.managed_server.restart(db_path=desired_db, wait_for_port=needs_transport)
            self._server_exited = False
            self._process_log_boundary_pending = True
            self._active_server_db_path = desired_db
            if needs_transport:
                self.transport.connect(current_user)
            return

        if self._active_server_db_path is not None:
            current_db = Path(os.path.realpath(self._active_server_db_path))
            if current_db == desired_db and not leave_restart_command:
                if needs_transport:
                    self.managed_server.require_transport()
                return

        if self._active_server_db_path is None:
            current_db = Path(os.path.realpath(self.managed_server.db_path))
            if current_db == desired_db and not leave_restart_command:
                if needs_transport:
                    self.managed_server.require_transport()
                self._active_server_db_path = desired_db
                return
            # Capture the last known-good selection before attempting a switch.
            # A failed restart may mutate server internals, but it must not make
            # the runner trust the requested database on the next case.
            self._active_server_db_path = current_db

        current_user = getattr(self.transport, "current_user", "programmer")
        self.transport.disconnect()
        self.managed_server.restart(db_path=desired_db, wait_for_port=needs_transport)
        self._server_exited = False
        self._process_log_boundary_pending = True
        self._active_server_db_path = desired_db

        if needs_transport and suite.setup is not None:
            self.transport.connect(current_user)

    def run_suite_teardown(self, suite: MooTestSuite) -> None:
        """Run suite-level teardown."""
        self.started_suite = None
        if self._server_exited:
            self._suites_setup_done.discard(suite.name)
            return
        if suite.setup and suite.name not in self._suites_setup_done:
            # Setup never ran, or a restart gave the server a fresh database.
            return
        if suite.teardown:
            if suite.teardown.permission:
                self._ensure_transport_connected()
                self.transport.switch_user(suite.teardown.permission)
            # Run teardown code as a single block (may contain multi-line constructs)
            code = (
                suite.teardown.code
                if isinstance(suite.teardown.code, str)
                else "\n".join(suite.teardown.code)
            )
            if code.strip():
                # Best effort - don't fail on teardown errors
                self._ensure_transport_connected()
                self.transport.execute(code)
            self._suites_setup_done.discard(suite.name)

    def run_test(self, test: MooTestCase) -> None:
        """Run a single test case.

        Args:
            test: The test case to run

        Raises:
            AssertionError: If the test expectation is not met
        """
        with self._command_timeout(test.timeout_ms):
            self._run_test(test)

    @contextmanager
    def _command_timeout(self, timeout_ms: int | None) -> Iterator[None]:
        """Make each command wait `timeout_ms` for its reply, when declared."""
        if timeout_ms is None:
            yield
            return
        previous = self.transport.command_timeout
        self.transport.command_timeout = timeout_ms / 1000.0
        try:
            yield
        finally:
            self.transport.command_timeout = previous

    def _run_test(self, test: MooTestCase) -> None:
        # Switch to required user for this test
        if test.permission and self._test_requires_transport(test):
            self._ensure_transport_connected()
            self.transport.switch_user(test.permission)

        # Record log file offset for assert_log steps
        self._snapshot_log_offset(settle_checkpoints=self._restarts_from_checkpoint(test))

        try:
            # Check if this is a multi-step test
            if test.has_steps():
                if self._declared_expectation_fields(test.expect):
                    raise AssertionError(
                        f"Test '{test.name}' multi-step test cannot have a top-level expectation"
                    )
                self._execute_steps(test)
            else:
                # Traditional single-execution test
                # Build combined code: setup + test
                # This keeps variables from setup available in test code
                code_parts = []

                # Add test setup code
                if test.setup:
                    for setup_code in test.setup.code_lines:
                        code_parts.append(setup_code)

                # Add the actual test code
                test_code = test.get_code_to_execute()
                code_parts.append(test_code)

                # Combine into single execution
                combined_code = "\n".join(code_parts)
                self._ensure_transport_connected()
                result = self.transport.execute(combined_code)

                # Verify expectations
                self._verify_expectations(test, result)

        except TimeoutError as exc:
            # A command got no reply. The server's own log is the only record of
            # what it was doing, so carry it in the failure.
            raise TimeoutError(f"{exc}\n{self._log_excerpt_for_timeout()}") from exc

        finally:
            # Run test teardown (always, even on failure)
            if test.teardown and not self._server_exited:
                for code in test.teardown.code_lines:
                    self._ensure_transport_connected()
                    self.transport.execute(code)

    @staticmethod
    def _restarts_from_checkpoint(test: MooTestCase) -> bool:
        """Whether a step restarts the server from a checkpoint this test requests."""
        return any(
            step.restart_server is not None
            and step.restart_server.checkpoint_timeout_ms is not None
            for step in [*test.steps, *test.cleanup]
        )

    def _snapshot_log_offset(self, settle_checkpoints: bool = False) -> None:
        """Record the current end-of-file position of the log file.

        Called at the start of each test so that assert_log normally checks
        entries written during this test.  After a managed launch, preserve
        that process's pre-launch boundary so startup output remains visible.

        With ``settle_checkpoints``, checkpoints that earlier tests requested
        from the running server are published before the file boundary is
        taken, so a checkpoint restart adopts only output this test requested.
        """
        if self._process_log_boundary_pending and self.managed_server is not None:
            self._log_offset = self.managed_server.process_log_offset
            self._file_boundary = self.managed_server.process_file_snapshot
            self._process_log_boundary_pending = False
            return
        if settle_checkpoints and self.managed_server is not None and not self._server_exited:
            # The round trip makes every earlier dump_database() request log
            # its line before the log is read.
            self._ensure_transport_connected()
            self.transport.execute("return 0;")
            self.managed_server.settle_checkpoint_output()
        if self.log_file_path is None:
            self._log_offset = 0
        else:
            try:
                self._log_offset = os.path.getsize(self.log_file_path)
            except OSError:
                self._log_offset = 0
        self._file_boundary = (
            snapshot_regular_files(self.server_dir) if self.server_dir is not None else {}
        )

    def _read_log_since_offset(self) -> str:
        """Read log file content from saved offset to current end.

        Returns:
            New log content since the offset was recorded, or empty string
            if log file is unavailable.
        """
        if self.log_file_path is None:
            return ""
        try:
            with open(self.log_file_path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self._log_offset)
                return f.read()
        except OSError:
            return ""

    def _log_excerpt_for_timeout(self, limit: int = 4000) -> str:
        """Describe the server log written during this test for a timeout failure."""
        if self.log_file_path is None:
            return "Server log: no log file is configured (use --moo-log-file)."
        content = self._read_log_since_offset()
        if not content:
            return "Server log since test start: empty."
        if len(content) > limit:
            return f"Server log since test start (last {limit} characters):\n{content[-limit:]}"
        return f"Server log since test start:\n{content}"

    def _execute_steps(self, test: MooTestCase) -> None:
        """Execute a multi-step test.

        Args:
            test: The test case with steps

        Raises:
            AssertionError: If any step's expectation is not met
        """
        variables: dict[str, Any] = {}
        connections: dict[str, TestConnection] = {}

        try:
            for step in test.steps:
                self._validate_step_expectation_route(step, test.name)

                if (self._server_exited and step.assert_log is None and step.assert_file is None
                        and step.restart_server is None and step.rename_file is None):
                    raise AssertionError(
                        f"Test '{test.name}' may use only assert_log or assert_file after "
                        "wait_for_server_exit"
                    )
                # Switch permission if step specifies different one
                if step.as_:
                    self._ensure_transport_connected()
                    self.transport.switch_user(step.as_)

                # Handle allocate_port step
                if step.allocate_port:
                    if step.allocate_port.reserve_before_start and self.managed_server is not None:
                        fixture_port = self.managed_server.take_fixture_port()
                    else:
                        fixture_port = find_free_port()
                    variables[step.allocate_port.capture] = fixture_port
                    continue

                # Handle new_connection step
                if step.new_connection:
                    self._ensure_transport_connected()
                    port = step.new_connection.port
                    if isinstance(port, str):
                        port = self._substitute_variables(port, variables)
                    if port is not None:
                        port = int(port)
                    conn = self.transport.open_connection(port=port)
                    connections[step.new_connection.capture] = conn
                    continue

                # Handle send step
                if step.send:
                    self._ensure_transport_connected()
                    conn_name = step.send.connection
                    if conn_name not in connections:
                        raise AssertionError(
                            f"Unknown connection '{conn_name}'. Available: "
                            f"{list(connections.keys())}"
                        )
                    text = self._substitute_variables(step.send.text, variables)
                    output_lines = connections[conn_name].send(
                        text, until=self._expected_output(step)
                    )

                    if step.capture:
                        variables[step.capture] = output_lines

                    if step.expect and step.expect.output:
                        self._verify_output(
                            step.expect.output, output_lines, f"send on '{conn_name}'"
                        )
                    continue

                # Handle send_bytes step
                if step.send_bytes:
                    self._ensure_transport_connected()
                    conn_name = step.send_bytes.connection
                    if conn_name not in connections:
                        raise AssertionError(
                            f"Unknown connection '{conn_name}'. Available: "
                            f"{list(connections.keys())}"
                        )
                    data = bytes.fromhex(step.send_bytes.hex) * step.send_bytes.repeat
                    output_lines = connections[conn_name].send_bytes(
                        data, until=self._expected_output(step)
                    )

                    if step.capture:
                        variables[step.capture] = output_lines

                    if step.expect and step.expect.output:
                        self._verify_output(
                            step.expect.output, output_lines, f"send_bytes on '{conn_name}'"
                        )
                    continue

                # Handle read_connection step
                if step.read_connection:
                    self._ensure_transport_connected()
                    conn_name = step.read_connection.connection
                    if conn_name not in connections:
                        raise AssertionError(
                            f"Unknown connection '{conn_name}'. Available: "
                            f"{list(connections.keys())}"
                        )
                    output_lines = connections[conn_name].read(
                        until=self._expected_output(step)
                    )

                    if step.capture:
                        variables[step.capture] = output_lines

                    if step.expect and step.expect.output:
                        self._verify_output(
                            step.expect.output, output_lines, f"read on '{conn_name}'"
                        )
                    continue

                # Handle close_connection step
                if step.close_connection:
                    conn_name = step.close_connection
                    if conn_name in connections:
                        connections[conn_name].close()
                        del connections[conn_name]
                    continue

                # Handle wait step (pause for N milliseconds)
                if step.wait is not None:
                    time.sleep(step.wait / 1000)
                    continue

                # Handle assert_log step
                if step.assert_log:
                    self._execute_assert_log(step.assert_log, test.name)
                    continue

                # Handle assert_file step
                if step.assert_file:
                    self._execute_assert_file(step.assert_file, test.name)
                    continue

                # Handle write_file step
                if step.write_file:
                    self._execute_write_file(step.write_file, test.name)
                    continue

                # Handle write_stdin step
                if step.write_stdin:
                    self._execute_write_stdin(
                        self._substitute_variables(step.write_stdin.text, variables),
                        test.name,
                    )
                    continue

                # Handle restart_server step
                if step.signal_server is not None:
                    if self.managed_server is None:
                        raise AssertionError("signal_server requires a managed server")
                    self.managed_server.send_signal(step.signal_server)
                    continue

                if step.rename_file is not None:
                    self._execute_rename_file(step.rename_file.path, step.rename_file.to)
                    continue

                if step.chmod is not None:
                    self._execute_chmod(step.chmod.path, step.chmod.mode)
                    continue

                if step.restart_server:
                    self._execute_restart_server(
                        step.restart_server.wait_ms, test.name, down_ms=step.restart_server.down_ms,
                        checkpoint_timeout_ms=step.restart_server.checkpoint_timeout_ms,
                        reset_db=step.restart_server.reset_db,
                        ignore_sighup=step.restart_server.ignore_sighup,
                        arguments=step.restart_server.arguments,
                    )
                    continue

                if step.wait_for_server_exit:
                    self._execute_wait_for_server_exit(
                        step.wait_for_server_exit,
                        test.name,
                    )
                    continue

                # Check if this is a verb_setup step
                if step.verb_setup:
                    self._ensure_transport_connected()
                    result = self._execute_verb_setup(step.verb_setup, variables)
                    # Capture result if requested
                    if step.capture:
                        if result.success:
                            variables[step.capture] = result.value
                        else:
                            variables[step.capture] = result.error
                    # Verify expectation if present
                    if step.expect:
                        step_desc = f"verb_setup '{step.verb_setup.name}'"
                        self._verify_expectation(step.expect, result, step_desc)

                elif step.command is not None:
                    # Raw command step - for testing command parser
                    self._ensure_transport_connected()
                    command_text = step.command
                    command = self._substitute_variables(command_text, variables)
                    output_lines = self.transport.send_command(command)

                    # Note: command output is captured as list of lines, not as result value
                    # Capture is not typically used for commands, but we could capture output
                    if step.capture:
                        variables[step.capture] = output_lines

                    # Verify output expectation if present
                    if step.expect and step.expect.output:
                        step_desc = f"command '{command_text[:30]}...'"
                        self._verify_output(step.expect.output, output_lines, step_desc)

                else:
                    # Execute the step (run field)
                    self._ensure_transport_connected()
                    if step.run is None:
                        raise AssertionError(f"Test '{test.name}' has an empty execution step")
                    run_code = step.run
                    code = self._substitute_variables(run_code, variables)

                    # Wrap as expression if it doesn't look like a statement
                    # Check if code contains 'return' anywhere (for multi-line code)
                    stripped = code.strip()
                    has_return = "return " in stripped or stripped.startswith("return")
                    is_statement = any(
                        stripped.startswith(kw) for kw in ("if", "for", "while", "try")
                    )

                    if not has_return and not is_statement:
                        if not stripped.endswith(";"):
                            code = f"return {stripped};"
                        else:
                            code = f"return {stripped}"
                    else:
                        code = force_statement_mode(code)

                    # poll_ms reruns the code until the expectation holds.
                    poll_deadline = (
                        time.monotonic() + step.poll_ms / 1000.0 if step.poll_ms else None
                    )
                    while True:
                        result = self.transport.execute(code)

                        # Capture result if requested
                        if step.capture:
                            if result.success:
                                variables[step.capture] = result.value
                            else:
                                # Capture error for later use
                                variables[step.capture] = result.error

                        # Verify expectation if present
                        if not step.expect:
                            break
                        step_desc = f"step '{run_code[:30]}...'"
                        try:
                            self._verify_expectation(step.expect, result, step_desc)
                        except AssertionError:
                            if poll_deadline is None or time.monotonic() >= poll_deadline:
                                raise
                            time.sleep(POLL_INTERVAL)
                            continue
                        break

        finally:
            # Run cleanup steps (always, even on failure)
            for cleanup_step in test.cleanup if not self._server_exited else []:
                if cleanup_step.expect is not None:
                    raise AssertionError(
                        f"Test '{test.name}' cleanup steps cannot have expectations"
                    )
                if cleanup_step.chmod is not None:
                    self._execute_chmod(cleanup_step.chmod.path, cleanup_step.chmod.mode)
                    continue
                # Switch permission if cleanup step specifies different one
                if cleanup_step.as_:
                    self._ensure_transport_connected()
                    self.transport.switch_user(cleanup_step.as_)

                if cleanup_step.run is None:
                    raise AssertionError(f"Test '{test.name}' has a cleanup step without run code")
                cleanup_code = self._substitute_variables(cleanup_step.run, variables).strip()
                # eval() compiles statements: a bare expression needs its ";",
                # or the ignored compile error leaves the cleanup undone.
                if not cleanup_code.endswith(
                    (";", "endif", "endfor", "endwhile", "endfork", "endtry")
                ):
                    cleanup_code += ";"
                # Best effort - don't fail on cleanup errors
                self._ensure_transport_connected()
                self.transport.execute(cleanup_code)

            # Close any remaining connections
            for conn in connections.values():
                try:
                    conn.close()
                except Exception:
                    pass

    def _expected_output(self, step: TestStep) -> Callable[[list[str]], bool] | None:
        """Return a predicate telling a raw read its expected output has arrived."""
        if step.expect is None or step.expect.output is None:
            return None
        expected = step.expect.output

        def satisfied(lines: list[str]) -> bool:
            try:
                self._verify_output(expected, lines, "raw read")
            except AssertionError:
                return False
            return True

        return satisfied

    def _declared_expectation_fields(self, expect: Expectation) -> set[str]:
        """Return the fields a programmatically constructed expectation declares."""
        return {
            name
            for name in (
                "value",
                "error",
                "type",
                "match",
                "contains",
                "range",
                "satisfies",
                "notifications",
                "output",
            )
            if getattr(expect, name) is not None
        }

    def _validate_step_expectation_route(self, step: TestStep, test_name: str) -> None:
        """Defensively enforce action/expectation ownership for direct callers."""
        if step.expect is None:
            return

        actions = (
            "run",
            "command",
            "verb_setup",
            "allocate_port",
            "new_connection",
            "send",
            "send_bytes",
            "read_connection",
            "close_connection",
            "wait",
            "assert_log",
            "assert_file",
            "write_file",
            "write_stdin",
            "restart_server",
            "signal_server",
            "rename_file",
            "chmod",
            "wait_for_server_exit",
        )
        action = next((name for name in actions if getattr(step, name) is not None), "unknown")
        fields = self._declared_expectation_fields(step.expect)
        if action in {"run", "verb_setup"}:
            if "output" in fields:
                raise AssertionError(
                    f"Test '{test_name}' {action} does not support output expectations"
                )
            return
        if action in {"command", "send", "send_bytes", "read_connection"}:
            if fields != {"output"}:
                raise AssertionError(
                    f"Test '{test_name}' {action} only supports an output expectation"
                )
            return
        raise AssertionError(
            f"Test '{test_name}' {action} does not produce an expectation result"
        )

    def _execute_restart_server(
        self, wait_ms: int, test_name: str, down_ms: int = 0,
        checkpoint_timeout_ms: int | None = None,
        reset_db: bool = False, ignore_sighup: bool = False,
        arguments: list[str] | None = None,
    ) -> None:
        """Restart managed server and reconnect transport to the same user."""
        if self.managed_server is None:
            raise AssertionError(
                f"Test '{test_name}' uses restart_server but no managed server is configured "
                f"(use --server-command)"
            )
        current_user = getattr(self.transport, "current_user", "programmer")

        self.transport.disconnect()
        try:
            if reset_db or ignore_sighup or arguments is not None:
                self.managed_server.restart(
                    db_path=(self._active_server_db_path or self.managed_server.db_path)
                    if reset_db else None,
                    down_ms=down_ms, ignore_sighup=ignore_sighup,
                    arguments=arguments,
                    checkpoint_timeout_ms=checkpoint_timeout_ms,
                    checkpoint_boundary=(
                        self._file_boundary if checkpoint_timeout_ms is not None else None
                    ),
                )
            elif checkpoint_timeout_ms is None:
                self.managed_server.restart(down_ms=down_ms)
            else:
                self.managed_server.restart(
                    down_ms=down_ms, checkpoint_timeout_ms=checkpoint_timeout_ms,
                    checkpoint_boundary=self._file_boundary,
                )
        except RestartCommandError:
            # No server is running; the next test relaunches from a fresh database.
            self._server_exited = True
            raise
        self._log_offset = self.managed_server.process_log_offset
        self._file_boundary = self.managed_server.process_file_snapshot
        self._server_exited = False

        # Update transport endpoint in case a dynamic port changed.
        self.transport.host = self.managed_server.host
        self.transport.port = self.managed_server.port

        if wait_ms > 0:
            time.sleep(wait_ms / 1000.0)

        try:
            self.transport.connect(current_user)
        except Exception as exc:
            # The restart command's server can open its port and then exit on
            # the database it loaded; report that, not the socket error.
            failure = self.managed_server.restart_command_exit()
            if isinstance(failure, RestartCommandError):
                self._server_exited = True
                raise failure from exc
            raise

    def _execute_chmod(self, path: str, mode: int) -> None:
        """Change permissions only on an existing path confined to server_dir."""
        if self.server_dir is None:
            raise AssertionError("chmod requires server_dir")
        if os.name != "posix":
            raise AssertionError("chmod requires a POSIX host")
        target = require_confined_path(
            self.server_dir, Path(self.server_dir) / path, label="chmod path"
        )
        if not target.is_file() and not target.is_dir():
            raise AssertionError("chmod requires a regular file or directory")
        try:
            target.chmod(mode)
        except OSError as exc:
            raise AssertionError(f"chmod failed for {path!r}: {exc}") from exc

    def _execute_rename_file(self, source: str, destination: str) -> None:
        """Rotate a regular file under server_dir without replacing user data."""
        if self.server_dir is None:
            raise AssertionError("rename_file requires server_dir")
        base = Path(self.server_dir).resolve()
        paths = []
        for name in (source, destination):
            path = base / name
            try:
                path.resolve().relative_to(base)
            except ValueError as exc:
                raise AssertionError(f"rename_file path escapes server_dir: {name!r}") from exc
            if path.resolve() == base or path.is_symlink():
                raise AssertionError(f"rename_file requires a regular file: {name!r}")
            paths.append(path)
        if paths[1].exists():
            raise AssertionError(f"rename_file destination exists: {destination!r}")
        if not paths[0].is_file():
            raise AssertionError(f"rename_file source is not a regular file: {source!r}")
        try:
            paths[0].rename(paths[1])
        except OSError as exc:
            raise AssertionError(f"rename_file failed: {exc}") from exc

    def _execute_write_stdin(self, text: str, test_name: str) -> None:
        """Write text to the managed server process stdin."""
        if self.managed_server is None:
            raise AssertionError(
                f"Test '{test_name}' uses write_stdin but no managed server is configured "
                f"(use --server-command)"
            )
        try:
            self.managed_server.write_stdin(text)
        except ManagedServerLifecycleError:
            raise
        except RuntimeError as exc:
            raise AssertionError(f"Test '{test_name}' write_stdin failed: {exc}") from exc

    def _execute_wait_for_server_exit(
        self, expectation: WaitForServerExit, test_name: str
    ) -> None:
        """Observe natural exit and assert an exact code or portable termination."""
        if self.managed_server is None:
            raise AssertionError(
                f"Test '{test_name}' uses wait_for_server_exit but no managed server is "
                "configured (use --server-command)"
            )
        try:
            actual_exit_code = self.managed_server.wait_for_exit(expectation.timeout_ms)
        except (RuntimeError, TimeoutError) as exc:
            raise AssertionError(
                f"Test '{test_name}' wait_for_server_exit failed: {exc}"
            ) from exc
        self.transport.disconnect()
        self._server_exited = True
        self._log_offset = self.managed_server.process_log_offset
        self._file_boundary = self.managed_server.process_file_snapshot
        if expectation.exit_code is not None and actual_exit_code != expectation.exit_code:
            raise AssertionError(
                f"Test '{test_name}' wait_for_server_exit expected exit code "
                f"{expectation.exit_code}, got {actual_exit_code}"
            )
        if expectation.termination is not None:
            actual_termination = normalize_process_termination(actual_exit_code)
            if actual_termination != expectation.termination:
                raise AssertionError(
                    f"Test '{test_name}' wait_for_server_exit expected termination "
                    f"{expectation.termination!r}, got unrecognized process status "
                    f"{actual_exit_code}"
                )

    def _substitute_variables(self, code: str, variables: dict[str, Any]) -> str:
        """Substitute {varname} placeholders with captured values.

        Args:
            code: MOO code with {varname} placeholders
            variables: Dict of captured variable values

        Returns:
            Code with placeholders replaced by MOO literals
        """
        from .schema import _value_to_moo

        result = code
        for name, value in variables.items():
            placeholder = f"{{{name}}}"
            if placeholder in result:
                result = result.replace(placeholder, _value_to_moo(value))
        return result

    def _execute_verb_setup(self, vs: Any, variables: dict) -> ExecutionResult:
        """Create a verb on an object.

        Args:
            vs: VerbSetup instance with object, name, args, and code
            variables: Dict of captured variable values for substitution

        Returns:
            ExecutionResult from set_verb_code (last operation)
        """
        obj = self._substitute_variables(vs.object, variables)
        name = vs.name
        args_str = "{" + ", ".join(f'"{a}"' for a in vs.args) + "}"

        # Convert code to list of lines (set_verb_code requires a list)
        # Split on newlines and escape each line for MOO string
        code_lines = vs.code.split("\n")
        code_list_items = []
        for line in code_lines:
            # Escape backslashes and quotes for MOO string literal
            escaped = line.replace("\\", "\\\\").replace('"', '\\"')
            code_list_items.append(f'"{escaped}"')
        code_list_str = "{" + ", ".join(code_list_items) + "}"

        # Execute both add_verb and set_verb_code in ONE statement
        # This is necessary because MOO doesn't maintain variable scope between executions
        # Use return on set_verb_code to capture its result (empty list on success)
        combined_code = (
            f'add_verb({obj}, {{player, "xd", "{name}"}}, {args_str}); '
            f'return set_verb_code({obj}, "{name}", {code_list_str});'
        )
        return self.transport.execute(combined_code)

    def _execute_assert_log(self, assertion: LogAssertion, test_name: str) -> None:
        """Verify that the server log contains expected text.

        Reads log content written since the offset was recorded at test start.

        Args:
            assertion: LogAssertion with the text to search for
            test_name: Name of the test (for error messages)

        Raises:
            AssertionError: If the log file is not configured or the text is not found
        """
        if self.log_file_path is None:
            raise AssertionError(
                f"Test '{test_name}' uses assert_log but no log file is configured "
                f"(use --moo-log-file)"
            )

        new_content = self._read_log_since_offset()
        if assertion.timeout_ms:
            # Wait for text that must appear (schema forbids it with not_contains).
            deadline = time.monotonic() + assertion.timeout_ms / 1000.0
            while time.monotonic() < deadline and not (
                (assertion.contains is None or assertion.contains in new_content)
                and (
                    assertion.contains_any is None
                    or any(text in new_content for text in assertion.contains_any)
                )
            ):
                time.sleep(POLL_INTERVAL)
                new_content = self._read_log_since_offset()

        def _excerpt() -> str:
            excerpt = new_content[:500]
            if len(new_content) > 500:
                excerpt += f"... ({len(new_content)} bytes total)"
            return excerpt

        if assertion.contains is not None and assertion.contains not in new_content:
            raise AssertionError(
                f"Test '{test_name}' assert_log: expected log to contain "
                f"{assertion.contains!r}, but it was not found in new log entries.\n"
                f"Log content since test start:\n{_excerpt()}"
            )

        if assertion.contains_any is not None and not any(
            text in new_content for text in assertion.contains_any
        ):
            raise AssertionError(
                f"Test '{test_name}' assert_log: expected one of "
                f"{assertion.contains_any!r}, but none was found in new log entries.\n"
                f"Log content since test start:\n{_excerpt()}"
            )

        if assertion.not_contains is not None and assertion.not_contains in new_content:
            raise AssertionError(
                f"Test '{test_name}' assert_log: expected log to NOT contain "
                f"{assertion.not_contains!r}, but it was found in new log entries.\n"
                f"Log content since test start:\n{_excerpt()}"
            )

    def _execute_assert_file(self, assertion: FileAssertion, test_name: str) -> None:
        """Verify fresh file evidence through one validated descriptor."""
        if self.server_dir is None:
            raise AssertionError(
                f"Test '{test_name}' uses assert_file but no server directory is configured "
                f"(use --moo-server-dir)"
            )
        deadline = time.monotonic() + assertion.timeout_ms / 1000.0
        last_failure: AssertionError | None = None
        while True:
            descriptor: int | None = None
            try:
                descriptor, relative_key = self._open_validated_relative_file(
                    self.server_dir, assertion.path, test_name, "assert_file"
                )
            except FileNotFoundError:
                if not assertion.exists:
                    return
                last_failure = AssertionError(
                    f"Test '{test_name}' assert_file: expected file {assertion.path!r} "
                    "to exist but it does not"
                )
            except OSError as exc:
                last_failure = AssertionError(
                    f"Test '{test_name}' assert_file: could not open "
                    f"{assertion.path!r}: {exc}"
                )
            else:
                if not assertion.exists:
                    os.close(descriptor)
                    raise AssertionError(
                        f"Test '{test_name}' assert_file: expected file "
                        f"{assertion.path!r} to NOT exist but it does"
                    )
                try:
                    actual_bytes, actual_signature = self._read_stable_descriptor(
                        descriptor, assertion.path, test_name
                    )
                    boundary_signature = self._file_boundary.get(relative_key)
                    # Windows may finalize creation-time metadata lazily after
                    # close; identity, size, and mtime are the freshness proof.
                    if (
                        boundary_signature is not None
                        and boundary_signature[:4] == actual_signature[:4]
                    ):
                        raise AssertionError(
                            f"Test '{test_name}' assert_file: {assertion.path!r} predates "
                            "the current managed launch/test evidence boundary"
                        )
                    self._verify_file_bytes(
                        assertion, actual_bytes, test_name
                    )
                    return
                except AssertionError as exc:
                    last_failure = exc
                finally:
                    os.close(descriptor)

            if time.monotonic() >= deadline:
                assert last_failure is not None
                raise last_failure
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))

    def _verify_file_bytes(
        self, assertion: FileAssertion, actual_bytes: bytes, test_name: str
    ) -> None:
        """Apply content assertions to bytes from the already validated descriptor."""
        content = actual_bytes.decode("utf-8", errors="replace")
        if assertion.contains is not None and assertion.contains not in content:
            excerpt = content[:500]
            if len(content) > 500:
                excerpt += f"... ({len(content)} bytes total)"
            raise AssertionError(
                f"Test '{test_name}' assert_file: expected file {assertion.path!r} to contain "
                f"{assertion.contains!r}, but it was not found.\nFile content:\n{excerpt}"
            )

        if assertion.suspended_task is not None:
            self._verify_suspended_task(
                content, assertion.suspended_task, assertion.path, test_name
            )

        if assertion.equals_file is not None:
            if self.server_db_dir is None:
                raise AssertionError(
                    f"Test '{test_name}' assert_file uses equals_file but no server DB "
                    "directory is configured (use --server-db-dir)"
                )
            reference_descriptor: int | None = None
            try:
                reference_descriptor, _ = self._open_validated_relative_file(
                    self.server_db_dir,
                    assertion.equals_file,
                    test_name,
                    "assert_file equals_file",
                )
                expected_bytes, _ = self._read_stable_descriptor(
                    reference_descriptor, assertion.equals_file, test_name
                )
            except (FileNotFoundError, OSError) as exc:
                raise AssertionError(
                    f"Test '{test_name}' assert_file: could not compare bytes: {exc}"
                ) from exc
            finally:
                if reference_descriptor is not None:
                    os.close(reference_descriptor)
            if actual_bytes != expected_bytes:
                shared = min(len(actual_bytes), len(expected_bytes))
                mismatch = next(
                    (
                        index
                        for index in range(shared)
                        if actual_bytes[index] != expected_bytes[index]
                    ),
                    shared,
                )
                raise AssertionError(
                    f"Test '{test_name}' assert_file: {assertion.path!r} does not byte-match "
                    f"{assertion.equals_file!r}; first mismatch offset {mismatch}, "
                    f"actual length {len(actual_bytes)}, expected length {len(expected_bytes)}"
                )

    def _validated_relative_parts(
        self, relative_path: str, test_name: str, operation: str
    ) -> list[str]:
        """Reject absolute, empty, dot, and parent-traversal path syntax."""
        normalized = relative_path.replace("\\", "/")
        parts = normalized.split("/")
        if (
            not relative_path
            or os.path.isabs(relative_path)
            or re.match(r"^[A-Za-z]:", relative_path) is not None
            or any(part in {"", ".", ".."} for part in parts)
        ):
            raise AssertionError(
                f"Test '{test_name}' {operation}: unsafe relative path {relative_path!r}"
            )
        return parts

    def _validate_open_path_components(
        self, base: str, parts: list[str], test_name: str, operation: str
    ) -> os.stat_result:
        """Reject links/reparse points and require regular final-file identity."""
        current = base
        final_info: os.stat_result | None = None
        for index, part in enumerate(parts):
            current = os.path.join(current, part)
            info = os.lstat(current)
            if _is_link_or_reparse(info):
                raise AssertionError(
                    f"Test '{test_name}' {operation}: path component {part!r} is a "
                    "symlink or reparse point"
                )
            if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
                raise AssertionError(
                    f"Test '{test_name}' {operation}: path component {part!r} is not a directory"
                )
            final_info = info
        assert final_info is not None
        if not stat.S_ISREG(final_info.st_mode):
            raise AssertionError(
                f"Test '{test_name}' {operation}: target is not a regular file"
            )
        return final_info

    def _open_validated_relative_file(
        self,
        root: str,
        relative_path: str,
        test_name: str,
        operation: str,
    ) -> tuple[int, str]:
        """Open once, then prove the descriptor is still the validated path."""
        parts = self._validated_relative_parts(relative_path, test_name, operation)
        base = os.path.realpath(root)
        self._validate_open_path_components(base, parts, test_name, operation)
        target = os.path.join(base, *parts)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(target, flags)
        try:
            path_info = self._validate_open_path_components(
                base, parts, test_name, operation
            )
            descriptor_info = os.fstat(descriptor)
            if not stat.S_ISREG(descriptor_info.st_mode) or (
                path_info.st_dev,
                path_info.st_ino,
            ) != (descriptor_info.st_dev, descriptor_info.st_ino):
                raise AssertionError(
                    f"Test '{test_name}' {operation}: path identity changed during open"
                )
        except BaseException:
            os.close(descriptor)
            raise
        return descriptor, "/".join(parts)

    def _read_stable_descriptor(
        self, descriptor: int, display_path: str, test_name: str
    ) -> tuple[bytes, FileSnapshotSignature]:
        """Read through one descriptor and reject mutation during the read."""
        before = os.fstat(descriptor)
        os.lseek(descriptor, 0, os.SEEK_SET)
        chunks = []
        while True:
            chunk = os.read(descriptor, 64 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
        after = os.fstat(descriptor)
        data = b"".join(chunks)
        before_signature = file_snapshot_signature(before)
        after_signature = file_snapshot_signature(after)
        # Identity, size, and mtime show a write. ctime also moves when a server
        # adds or drops a hard link to the finished file, which leaves the bytes alone.
        if before_signature[:4] != after_signature[:4] or len(data) != after.st_size:
            raise AssertionError(
                f"Test '{test_name}' assert_file: {display_path!r} changed while being read"
            )
        return data, after_signature

    def _verify_suspended_task(
        self,
        content: str,
        expected: SuspendedTaskAssertion,
        display_path: str,
        test_name: str,
    ) -> None:
        """Verify roots inside the one suspended activation's state local."""
        try:
            state, owners = _parse_suspended_task_state(content)
        except ValueError as exc:
            raise AssertionError(
                f"Test '{test_name}' assert_file: {display_path!r} has invalid suspended-task "
                f"structure: {exc}"
            ) from exc
        if not isinstance(state, dict) or state.get("type") != "list":
            raise AssertionError(
                f"Test '{test_name}' assert_file: suspended state is not a list"
            )
        items = state.get("items")
        if not isinstance(items, list) or len(items) != 2:
            raise AssertionError(
                f"Test '{test_name}' assert_file: suspended state must contain exactly two roots"
            )
        waif, anonymous = items
        actual = (
            waif.get("class") if isinstance(waif, dict) else None,
            waif.get("owner") if isinstance(waif, dict) else None,
            anonymous.get("object") if isinstance(anonymous, dict) else None,
        )
        wanted = (expected.waif_class, expected.waif_owner, expected.anonymous_object)
        if actual != wanted:
            raise AssertionError(
                f"Test '{test_name}' assert_file: suspended state roots {actual!r} "
                f"do not match {wanted!r}"
            )
        actual_owner = owners.get(expected.anonymous_object)
        if actual_owner != expected.anonymous_owner:
            raise AssertionError(
                f"Test '{test_name}' assert_file: anonymous #{expected.anonymous_object} "
                f"owner {actual_owner!r} does not match {expected.anonymous_owner}"
            )

    def _execute_write_file(self, write_file: WriteFile, test_name: str) -> None:
        """Write a file to disk on the test host.

        Creates the file (and any parent directories) at a path relative to
        server_dir. Uses the same path safety checks as assert_file.

        Args:
            write_file: WriteFile with path and content
            test_name: Name of the test (for error messages)

        Raises:
            AssertionError: If server_dir is not configured or path escapes
                server_dir
        """
        if self.server_dir is None:
            raise AssertionError(
                f"Test '{test_name}' uses write_file but no server directory is configured "
                f"(use --moo-server-dir)"
            )

        # Resolve the path relative to server_dir
        base = os.path.realpath(self.server_dir)
        target = os.path.realpath(os.path.join(base, write_file.path))

        # Path safety: ensure resolved path is inside server_dir
        if not target.startswith(base + os.sep) and target != base:
            raise AssertionError(
                f"Test '{test_name}' write_file: path {write_file.path!r} resolves to "
                f"{target!r} which is outside server directory {base!r}"
            )

        # Create parent directories if they don't exist
        parent = os.path.dirname(target)
        os.makedirs(parent, exist_ok=True)

        # Write the file
        try:
            with open(target, "w", encoding="utf-8") as f:
                f.write(write_file.content)
        except OSError as e:
            raise AssertionError(
                f"Test '{test_name}' write_file: could not write file {write_file.path!r}: {e}"
            )

    def _verify_expectation(
        self, expect: Expectation, result: ExecutionResult, context: str
    ) -> None:
        """Verify a single expectation against a result.

        Args:
            expect: The expectation to verify
            result: The execution result
            context: Context string for error messages (e.g., test name or step description)
        """
        if expect.output is not None:
            raise AssertionError(f"{context} result expectation cannot contain output")

        success_fields = (
            expect.value,
            expect.type,
            expect.contains,
            expect.range,
            expect.satisfies,
        )
        has_success_assertion = any(value is not None for value in success_fields)

        # An explicit error expectation selects the error result path. Compatible
        # message and notification assertions are still enforced below.
        if expect.error is not None:
            self._verify_error(expect.error, result, context)
            if expect.match is not None:
                error_text = result.error_message or str(result.error)
                self._verify_match(expect.match, error_text, context)
        elif (
            not result.success
            and not has_success_assertion
            and expect.match is not None
            and result.error_message
        ):
            # Match-only expectations retain their documented ability to match
            # non-MOO error text.
            self._verify_match(expect.match, result.error_message, context)
        elif not result.success:
            raise AssertionError(
                f"{context} expected success but got error: {result.error or result.error_message}"
            )
        if result.success or expect.error is not None:
            # Enforce every compatible result assertion; none may short-circuit
            # the assertions that follow it.
            if expect.match is not None and expect.error is None:
                self._verify_match(expect.match, result.value, context)
            if expect.value is not None:
                self._verify_value(expect.value, result.value, context)
            if expect.type is not None:
                self._verify_type(expect.type, result.value, context)
            if expect.contains is not None:
                self._verify_contains(expect.contains, result.value, context)
            if expect.range is not None:
                self._verify_range(expect.range, result.value, context)
            if expect.satisfies is not None:
                self._verify_satisfies(expect.satisfies, result.value, context)

        if expect.notifications is not None:
            self._verify_notifications(expect.notifications, result.notifications, context)

    def _verify_expectations(self, test: MooTestCase, result: ExecutionResult) -> None:
        """Verify test result against expectations.

        Args:
            test: The test case with expectations
            result: The execution result to verify

        Raises:
            AssertionError: If any expectation is not met
        """
        self._verify_expectation(test.expect, result, test.name)

    def _verify_error(self, expected_error: str, result: ExecutionResult, test_name: str) -> None:
        """Verify that an error was returned."""
        if result.success:
            raise AssertionError(
                f"Test '{test_name}' expected error {expected_error}, "
                f"but got success with value: {result.value!r}"
            )

        if result.error is None:
            raise AssertionError(
                f"Test '{test_name}' expected error {expected_error}, "
                f"but got non-MOO error: {result.error_message}"
            )

        # Compare error codes
        actual_error = (
            result.error.value if isinstance(result.error, MooError) else str(result.error)
        )
        if actual_error != expected_error:
            raise AssertionError(
                f"Test '{test_name}' expected error {expected_error}, but got {actual_error}"
            )

    def _verify_value(self, expected: Any, actual: Any, test_name: str) -> None:
        """Verify exact value match."""
        if not self._values_equal(expected, actual):
            raise AssertionError(
                f"Test '{test_name}' expected value {expected!r}, but got {actual!r}"
            )

    def _values_equal(self, expected: Any, actual: Any) -> bool:
        """Compare values with type flexibility.

        Handles:
        - Exact matches
        - Float comparison with tolerance
        - List/dict comparison
        - Error code comparisons (string vs MooError enum)
        """
        # Handle None
        if expected is None and actual is None:
            return True

        # Handle error comparison: "E_PERM" (string) should equal MooError.E_PERM
        if isinstance(expected, str) and expected.startswith("E_"):
            if isinstance(actual, MooError):
                return expected == actual.value
            if isinstance(actual, str) and actual.startswith("E_"):
                return expected == actual

        # Reverse: MooError vs string
        if isinstance(actual, str) and actual.startswith("E_"):
            if isinstance(expected, MooError):
                return actual == expected.value

        # Handle ObjNum comparison: "#2" (string) should equal 2 (int from ObjNum)
        if isinstance(expected, str) and expected.startswith("#"):
            try:
                expected_num = int(expected[1:])
                if isinstance(actual, int):
                    return expected_num == actual
            except ValueError:
                pass

        # Reverse: int vs "#N" string
        if isinstance(actual, str) and actual.startswith("#"):
            try:
                actual_num = int(actual[1:])
                if isinstance(expected, int):
                    return expected == actual_num
            except ValueError:
                pass

        # Handle floats with tolerance
        if isinstance(expected, float) and isinstance(actual, (int, float)):
            return abs(expected - actual) < 1e-9

        # Handle int/float comparison
        if isinstance(expected, int) and isinstance(actual, float):
            return expected == actual

        # Handle lists
        if isinstance(expected, list) and isinstance(actual, list):
            if len(expected) != len(actual):
                return False
            return all(self._values_equal(e, a) for e, a in zip(expected, actual))

        # Handle dicts
        if isinstance(expected, dict) and isinstance(actual, dict):
            if len(expected) != len(actual):
                return False
            # Build key mapping to handle error keys (string "E_ARGS" == MooError.E_ARGS)
            for exp_key in expected:
                # Find matching actual key
                actual_key = None
                for ak in actual:
                    if self._keys_equal(exp_key, ak):
                        actual_key = ak
                        break
                if actual_key is None:
                    return False
                if not self._values_equal(expected[exp_key], actual[actual_key]):
                    return False
            return True

        # Direct comparison
        return expected == actual

    def _keys_equal(self, expected_key: Any, actual_key: Any) -> bool:
        """Compare dict keys with error handling."""
        # Handle error: "E_ARGS" == MooError.E_ARGS
        if isinstance(expected_key, str) and expected_key.startswith("E_"):
            if isinstance(actual_key, MooError):
                return expected_key == actual_key.value
            if isinstance(actual_key, str):
                return expected_key == actual_key
        if isinstance(actual_key, str) and actual_key.startswith("E_"):
            if isinstance(expected_key, MooError):
                return actual_key == expected_key.value

        # Handle ObjNum: "#2" == 2
        if isinstance(expected_key, str) and expected_key.startswith("#"):
            try:
                expected_num = int(expected_key[1:])
                if isinstance(actual_key, int):
                    return expected_num == actual_key
            except ValueError:
                pass
        if isinstance(actual_key, str) and actual_key.startswith("#"):
            try:
                actual_num = int(actual_key[1:])
                if isinstance(expected_key, int):
                    return expected_key == actual_num
            except ValueError:
                pass

        return expected_key == actual_key

    def _verify_type(self, expected_type: str, actual: Any, test_name: str) -> None:
        """Verify value type."""
        actual_type = self._get_moo_type(actual)
        if actual_type != expected_type:
            raise AssertionError(
                f"Test '{test_name}' expected type {expected_type}, "
                f"but got {actual_type} (value: {actual!r})"
            )

    def _get_moo_type(self, value: Any) -> str:
        """Get MOO type name for a value."""
        if isinstance(value, bool):
            return "bool"
        if isinstance(value, int):
            return "int"
        if isinstance(value, float):
            return "float"
        if isinstance(value, str):
            # Check if it's an anonymous object (*#N format - ToastStunt style)
            if value.startswith("*#") and len(value) > 2:
                try:
                    int(value[2:])
                    return "anon"
                except ValueError:
                    pass
            # Check if it's an anonymous object (anon:#N format - alternate)
            if value.startswith("anon:#"):
                return "anon"
            # Check if it's anonymous object (*anonymous* format - Toast return)
            if value == "*anonymous*":
                return "anon"
            # Check if it's a regular object (#N format)
            if value.startswith("#") and len(value) > 1:
                # Verify it's a valid object number format
                try:
                    int(value[1:])
                    return "obj"
                except ValueError:
                    pass
            # Check if it's an error value
            if value.startswith("E_"):
                return "err"
            return "str"
        if isinstance(value, list):
            return "list"
        if isinstance(value, dict):
            return "map"
        return "unknown"

    def _verify_match(self, pattern: str, actual: Any, test_name: str) -> None:
        """Verify regex match on string result.

        For strings: pattern must match somewhere in the string.
        For lists: pattern must match in at least one element (converted to string).
        """
        if isinstance(actual, list):
            # Check if pattern matches any element in the list
            for item in actual:
                if re.search(pattern, str(item)):
                    return  # Found a match
            raise AssertionError(
                f"Test '{test_name}' pattern {pattern!r} not found in any element of {actual!r}"
            )
        elif not isinstance(actual, str):
            raise AssertionError(
                f"Test '{test_name}' expected string or list for match, "
                f"but got {type(actual).__name__}: {actual!r}"
            )
        elif not re.search(pattern, actual):
            raise AssertionError(f"Test '{test_name}' pattern {pattern!r} not found in {actual!r}")

    def _verify_contains(self, expected: Any, actual: Any, test_name: str) -> None:
        """Verify that actual contains expected value."""
        if isinstance(actual, list):
            if expected not in actual:
                raise AssertionError(
                    f"Test '{test_name}' expected list to contain {expected!r}, "
                    f"but list is {actual!r}"
                )
        elif isinstance(actual, dict):
            if expected not in actual:
                raise AssertionError(
                    f"Test '{test_name}' expected map to contain key {expected!r}, "
                    f"but map is {actual!r}"
                )
        elif isinstance(actual, str):
            if expected not in actual:
                raise AssertionError(
                    f"Test '{test_name}' expected string to contain {expected!r}, "
                    f"but string is {actual!r}"
                )
        else:
            raise AssertionError(
                f"Test '{test_name}' contains check requires list, map, or string, "
                f"but got {type(actual).__name__}"
            )

    def _verify_range(self, expected_range: list[float], actual: Any, test_name: str) -> None:
        """Verify value is within range [min, max]."""
        if not isinstance(actual, (int, float)):
            raise AssertionError(
                f"Test '{test_name}' range check requires numeric value, "
                f"but got {type(actual).__name__}: {actual!r}"
            )

        min_val, max_val = expected_range
        if not (min_val <= actual <= max_val):
            raise AssertionError(
                f"Test '{test_name}' expected value in range [{min_val}, {max_val}], "
                f"but got {actual}"
            )

    def _verify_notifications(
        self, expected: list[str], actual: list[dict], test_name: str
    ) -> None:
        """Verify expected notifications were sent."""
        actual_msgs = [n.get("message", "") for n in actual]

        for expected_msg in expected:
            found = False
            for actual_msg in actual_msgs:
                if expected_msg in actual_msg:
                    found = True
                    break

            if not found:
                raise AssertionError(
                    f"Test '{test_name}' expected notification {expected_msg!r}, "
                    f"but only got: {actual_msgs}"
                )

    def _verify_satisfies(self, predicate: str, actual: Any, test_name: str) -> None:
        """Evaluate a MOO predicate with ``__actual__`` bound to the result."""
        from .schema import _value_to_moo

        if "__actual__" not in predicate:
            raise AssertionError(
                f"Test '{test_name}' satisfies predicate must reference __actual__: {predicate!r}"
            )
        if self._contains_anonymous_value(actual):
            raise AssertionError(
                f"Test '{test_name}' satisfies result cannot be round-tripped to MOO: {actual!r}"
            )

        moo_value = _value_to_moo(actual)
        self._ensure_transport_connected()
        predicate_result = self.transport.execute(
            f"__actual__ = {moo_value}; return !(!({predicate}));"
        )

        if not predicate_result.success:
            raise AssertionError(
                f"Test '{test_name}' satisfies predicate {predicate!r} failed: "
                f"{predicate_result.error or predicate_result.error_message}"
            )

        if predicate_result.value != 1:
            raise AssertionError(
                f"Test '{test_name}' result {actual!r} does not satisfy predicate {predicate!r}"
            )

    def _contains_anonymous_value(self, value: Any) -> bool:
        """Return whether a parsed result contains a non-round-trippable anonymous object."""
        if isinstance(value, str):
            return self._get_moo_type(value) == "anon"
        if isinstance(value, list):
            return any(self._contains_anonymous_value(item) for item in value)
        if isinstance(value, dict):
            return any(
                self._contains_anonymous_value(key) or self._contains_anonymous_value(item)
                for key, item in value.items()
            )
        return False

    def _verify_output(self, expected: Any, actual: list[str], context: str) -> None:
        """Verify output from raw command matches expectation.

        Args:
            expected: OutputExpect with exact, match, or contains
            actual: List of output lines from command
            context: Context string for error messages
        """
        # Import here to avoid circular dependency
        from .schema import OutputExpect

        if not isinstance(expected, OutputExpect):
            raise AssertionError(f"{context} invalid output expectation type: {type(expected)}")

        # Join lines for matching
        joined = "\n".join(actual)

        if expected.exact is not None:
            # Exact match
            if isinstance(expected.exact, list):
                if actual != expected.exact:
                    raise AssertionError(
                        f"{context} expected output lines {expected.exact!r}, but got {actual!r}"
                    )
            else:
                # Single string - match against joined output
                if joined != expected.exact:
                    raise AssertionError(
                        f"{context} expected output {expected.exact!r}, but got {joined!r}"
                    )
        if expected.match is not None:
            # Regex match on joined output
            if not re.search(expected.match, joined):
                raise AssertionError(
                    f"{context} pattern {expected.match!r} not found in output {joined!r}"
                )
        if expected.contains is not None:
            # Substring match on joined output
            if expected.contains not in joined:
                raise AssertionError(
                    f"{context} expected output to contain {expected.contains!r}, "
                    f"but got {joined!r}"
                )
