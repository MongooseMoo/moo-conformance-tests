"""Test execution engine for YAML conformance tests.

Executes test cases defined in YAML format against a MOO transport.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

from .capability_probes import CapabilityProbes, RestartEngine
from .expectations import ConformanceAssertionError, verify_expectation, verify_output
from .file_evidence import excerpt, open_confined_file, read_stable_file, verify_file_content
from .moo_literals import quote_moo_string, value_to_moo
from .path_confinement import require_confined_path
from .schema import (
    ACTIONS_WITHOUT_SERVER,
    EXPECTATION_FIELDS,
    OUTPUT_ACTIONS,
    RESULT_ACTIONS,
    AllocatePort,
    Chmod,
    Expectation,
    FileAssertion,
    LogAssertion,
    MooTestCase,
    MooTestSuite,
    NewConnection,
    RestartServer,
    TestStep,
    VerbSetup,
    WaitForServerExit,
    force_statement_mode,
)
from .server import (
    FileSnapshotSignature,
    ManagedServer,
    ManagedServerLifecycleError,
    RestartCommandError,
    find_free_port,
    normalize_process_termination,
    snapshot_regular_files,
)
from .server_files import change_mode, rename_file, write_file
from .transport import ExecutionResult, MooTransport, OutputPredicate, TestConnection

# Pause between checks while a step waits for an event (poll_ms, assert_log timeout_ms).
POLL_INTERVAL = 0.05
# Step actions that make a suite or test need a live server connection.
TRANSPORT_ACTIONS = frozenset(
    {"run", "command", "verb_setup", "new_connection", "send", "restart_server"}
)


@dataclass
class _StepContext:
    """What the steps of one test share."""

    test_name: str
    variables: dict[str, object] = field(default_factory=dict)
    connections: dict[str, TestConnection] = field(default_factory=dict)

    def substitute(self, code: str) -> str:
        """Replace each ``{name}`` of a captured variable with its MOO literal."""
        for name, value in self.variables.items():
            placeholder = f"{{{name}}}"
            if placeholder in code:
                code = code.replace(placeholder, value_to_moo(value))
        return code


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
    ) -> None:
        self.transport = transport
        self.probes = CapabilityProbes(transport)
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
        self.restart_engine: RestartEngine | None = None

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
            if suite.setup.permission:
                self._switch_user(suite.setup.permission)
            # Ruby calls evaluate() separately for each statement and ignores
            # errors, so each line runs on its own and its result is dropped.
            for statement in suite.setup.text.split("\n"):
                if statement.strip():
                    self._ensure_transport_connected()
                    self.transport.execute(statement.strip())
            self._suites_setup_done.add(suite.name)

    def prepare_suite_environment(self, suite: MooTestSuite) -> None:
        """Select and connect to the suite database before admission probes."""
        self._ensure_suite_server_db(suite)
        if self.managed_server is not None and self._suite_requires_transport(suite):
            self._ensure_transport_connected()

    def _ensure_transport_connected(self) -> None:
        """Reconnect the transport if it was disconnected by a server restart."""
        if self._server_exited:
            raise ConformanceAssertionError(
                "Managed server exited naturally; a fresh managed launch is required"
            )
        if getattr(self.transport, "sock", None) is None:
            self.transport.connect(self._current_user())

    def _current_user(self) -> str:
        user: str = getattr(self.transport, "current_user", "programmer")
        return user

    def _resolve_suite_server_db(self, suite: MooTestSuite, server: ManagedServer) -> Path:
        """Resolve the database file a suite wants the managed server to use."""
        if suite.server_db is None:
            default_db = Path(server.default_db_path)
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
        return (
            suite.setup is not None
            or suite.teardown is not None
            or bool(suite.requires.builtins)
            or suite.requires.min_version is not None
            or any(map(_needs_transport, suite.tests))
        )

    def _ensure_suite_server_db(self, suite: MooTestSuite) -> None:
        """Switch the managed server to the suite's requested database if needed."""
        server = self.managed_server
        if server is None:
            if suite.server_db is not None:
                raise ConformanceAssertionError(
                    f"Test suite '{suite.name}' uses server_db but no managed server is configured "
                    f"(use --server-command)"
                )
            return

        desired_db = self._resolve_suite_server_db(suite, server)
        needs_transport = self._suite_requires_transport(suite)

        # With --restart-server-command, a kept-database restart left the other
        # engine running (or it failed to start). Every test begins on the
        # --server-command engine with a fresh database, where no suite setup
        # has run yet.
        leave_restart_command = server.on_restart_command is True
        if leave_restart_command:
            self._suites_setup_done.clear()

        if self._server_exited:
            current_user = self._current_user()
            self._relaunch(server, desired_db, needs_transport)
            if needs_transport:
                self.transport.connect(current_user)
            return

        # Name the running database before attempting a switch. A failed restart
        # may mutate server internals, but it must not make the runner trust the
        # requested database on the next case.
        running_db = Path(os.path.realpath(self._active_server_db_path or server.db_path))
        if running_db == desired_db and not leave_restart_command:
            if needs_transport:
                server.require_transport()
            self._active_server_db_path = running_db
            return
        self._active_server_db_path = running_db

        current_user = self._current_user()
        self.transport.disconnect()
        self._relaunch(server, desired_db, needs_transport)
        if needs_transport and suite.setup is not None:
            self.transport.connect(current_user)

    def _relaunch(self, server: ManagedServer, database: Path, needs_transport: bool) -> None:
        """Restart the managed server on a fresh copy of a database."""
        server.restart(db_path=database, wait_for_port=needs_transport)
        self._server_exited = False
        self._process_log_boundary_pending = True
        self._active_server_db_path = database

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
                self._switch_user(suite.teardown.permission)
            # One program, because teardown may contain multi-line constructs.
            # Its errors are ignored.
            if suite.teardown.text.strip():
                self._ensure_transport_connected()
                self.transport.execute(suite.teardown.text)
            self._suites_setup_done.discard(suite.name)

    def run_test(self, test: MooTestCase) -> None:
        """Run a single test case.

        Args:
            test: The test case to run

        Raises:
            ConformanceAssertionError: If the test expectation is not met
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
        if test.permission and _needs_transport(test):
            self._switch_user(test.permission)

        # Record log file offset for assert_log steps
        self._snapshot_log_offset(settle_checkpoints=self._restarts_from_checkpoint(test))

        try:
            if test.has_steps():
                if _declared_expectations(test.expect):
                    raise ConformanceAssertionError(
                        f"Test '{test.name}' multi-step test cannot have a top-level expectation"
                    )
                self._execute_steps(test)
            else:
                # Setup and test run as one program, so the test sees setup's variables.
                setup = test.setup.code_lines if test.setup else []
                code = "\n".join([*setup, test.get_code_to_execute()])
                self._ensure_transport_connected()
                result = self.transport.execute(code)
                verify_expectation(test.expect, result, test.name, self._execute_predicate)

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
            self._adopt_process_boundary(self.managed_server)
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

    def _adopt_process_boundary(self, server: ManagedServer) -> None:
        """Check logs and files against the state just before the server's latest launch."""
        self._log_offset = server.process_log_offset
        self._file_boundary = server.process_file_snapshot

    def _execute_steps(self, test: MooTestCase) -> None:
        """Run a multi-step test, then its cleanup steps even after a failure.

        Raises:
            ConformanceAssertionError: If any step's expectation is not met
        """
        context = _StepContext(test.name)
        try:
            for step in test.steps:
                self._execute_step(step, context)
        finally:
            if not self._server_exited:
                for step in test.cleanup:
                    self._execute_cleanup_step(step, context)
            for connection in context.connections.values():
                with suppress(Exception):
                    connection.close()

    def _execute_step(self, step: TestStep, context: _StepContext) -> None:
        """Run one step: the single action field it sets."""
        _check_step_expectation(step, context.test_name)
        if self._server_exited and step.action not in {"restart_server", *ACTIONS_WITHOUT_SERVER}:
            raise ConformanceAssertionError(
                f"Test '{context.test_name}' may use only assert_log or assert_file after "
                "wait_for_server_exit"
            )
        if step.as_:
            self._switch_user(step.as_)

        if step.run is not None:
            self._execute_run(step, step.run, context)
        elif step.command is not None:
            self._execute_command(step, step.command, context)
        elif step.verb_setup is not None:
            self._execute_verb_setup(step, step.verb_setup, context)
        elif step.allocate_port is not None:
            self._execute_allocate_port(step.allocate_port, context)
        elif step.new_connection is not None:
            self._execute_new_connection(step.new_connection, context)
        elif step.send is not None:
            text = context.substitute(step.send.text)
            self._read_from_connection(
                step, "send", step.send.connection, context, lambda c, until: c.send(text, until)
            )
        elif step.send_bytes is not None:
            data = bytes.fromhex(step.send_bytes.hex) * step.send_bytes.repeat
            self._read_from_connection(
                step,
                "send_bytes",
                step.send_bytes.connection,
                context,
                lambda c, until: c.send_bytes(data, until),
            )
        elif step.read_connection is not None:
            self._read_from_connection(
                step,
                "read",
                step.read_connection.connection,
                context,
                lambda c, until: c.read(until),
            )
        elif step.close_connection is not None:
            connection = context.connections.pop(step.close_connection, None)
            if connection is not None:
                connection.close()
        elif step.wait is not None:
            time.sleep(step.wait / 1000)
        elif step.assert_log is not None:
            self._execute_assert_log(step.assert_log, context.test_name)
        elif step.assert_file is not None:
            self._execute_assert_file(step.assert_file, context.test_name)
        elif step.write_file is not None:
            write_file(
                self._require_server_dir("write_file", context.test_name),
                step.write_file.path,
                step.write_file.content,
                f"Test '{context.test_name}' write_file",
            )
        elif step.write_stdin is not None:
            text = context.substitute(step.write_stdin.text)
            self._execute_write_stdin(text, context.test_name)
        elif step.restart_server is not None:
            self._execute_restart_server(step.restart_server, context.test_name)
        elif step.wait_for_server_exit is not None:
            self._execute_wait_for_server_exit(step.wait_for_server_exit, context.test_name)
        elif step.signal_server is not None:
            server = self._require_managed_server("signal_server", context.test_name)
            server.send_signal(step.signal_server)
        elif step.rename_file is not None:
            server_dir = self._require_server_dir("rename_file", context.test_name)
            rename_file(server_dir, step.rename_file.path, step.rename_file.to)
        elif step.chmod is not None:
            self._execute_chmod(step.chmod, context.test_name)
        else:
            raise ConformanceAssertionError(
                f"Test '{context.test_name}' has an empty execution step"
            )

    def _execute_cleanup_step(self, step: TestStep, context: _StepContext) -> None:
        """Run a cleanup step: code whose errors are ignored, or a chmod."""
        if step.expect is not None:
            raise ConformanceAssertionError(
                f"Test '{context.test_name}' cleanup steps cannot have expectations"
            )
        if step.chmod is not None:
            self._execute_chmod(step.chmod, context.test_name)
            return
        if step.as_:
            self._switch_user(step.as_)
        if step.run is None:
            raise ConformanceAssertionError(
                f"Test '{context.test_name}' has a cleanup step without run code"
            )
        code = context.substitute(step.run).strip()
        # eval() compiles statements: a bare expression needs its ";",
        # or the ignored compile error leaves the cleanup undone.
        if not code.endswith((";", "endif", "endfor", "endwhile", "endfork", "endtry")):
            code += ";"
        self._ensure_transport_connected()
        self.transport.execute(code)

    def _switch_user(self, user: str) -> None:
        self._ensure_transport_connected()
        self.transport.switch_user(user)

    def _execute_run(self, step: TestStep, run: str, context: _StepContext) -> None:
        """Run code; with ``poll_ms``, rerun it until the expectation holds."""
        self._ensure_transport_connected()
        code = _as_program(context.substitute(run))
        deadline = time.monotonic() + (step.poll_ms or 0) / 1000.0
        while True:
            result = self.transport.execute(code)
            try:
                self._record_result(step, result, f"step '{run[:30]}...'", context)
                return
            except ConformanceAssertionError:
                if step.poll_ms is None or time.monotonic() >= deadline:
                    raise
            time.sleep(POLL_INTERVAL)

    def _execute_command(self, step: TestStep, command: str, context: _StepContext) -> None:
        """Send a line to the command parser and check what it prints."""
        self._ensure_transport_connected()
        lines = self.transport.send_command(context.substitute(command))
        _record_output(step, lines, f"command '{command[:30]}...'", context)

    def _execute_verb_setup(self, step: TestStep, verb: VerbSetup, context: _StepContext) -> None:
        """Add a verb to an object; the step's result is set_verb_code()'s."""
        self._ensure_transport_connected()
        target = context.substitute(verb.object)
        name = quote_moo_string(verb.name)
        args = ", ".join(map(quote_moo_string, verb.args))
        code = ", ".join(map(quote_moo_string, verb.code.split("\n")))
        # One program does both, because variables do not survive between programs.
        result = self.transport.execute(
            f'add_verb({target}, {{player, "xd", {name}}}, {{{args}}}); '
            f"return set_verb_code({target}, {name}, {{{code}}});"
        )
        self._record_result(step, result, f"verb_setup '{verb.name}'", context)

    def _record_result(
        self, step: TestStep, result: ExecutionResult, description: str, context: _StepContext
    ) -> None:
        """Capture a step's value, or its error, and check its expectation."""
        if step.capture:
            context.variables[step.capture] = result.value if result.success else result.error
        if step.expect is not None:
            verify_expectation(step.expect, result, description, self._execute_predicate)

    def _execute_allocate_port(self, allocation: AllocatePort, context: _StepContext) -> None:
        if allocation.reserve_before_start and self.managed_server is not None:
            port = self.managed_server.take_fixture_port()
        else:
            port = find_free_port()
        context.variables[allocation.capture] = port

    def _execute_new_connection(self, new: NewConnection, context: _StepContext) -> None:
        self._ensure_transport_connected()
        port = None if new.port is None else int(context.substitute(str(new.port)))
        context.connections[new.capture] = self.transport.open_connection(port=port)

    def _read_from_connection(
        self,
        step: TestStep,
        operation: str,
        name: str,
        context: _StepContext,
        read: Callable[[TestConnection, OutputPredicate | None], list[str]],
    ) -> None:
        """Do an operation on a named connection and check the lines it returns."""
        self._ensure_transport_connected()
        connection = context.connections.get(name)
        if connection is None:
            raise ConformanceAssertionError(
                f"Unknown connection '{name}'. Available: {list(context.connections)}"
            )
        lines = read(connection, _expected_output(step))
        _record_output(step, lines, f"{operation} on '{name}'", context)

    def _require_managed_server(self, action: str, test_name: str) -> ManagedServer:
        if self.managed_server is None:
            raise ConformanceAssertionError(
                f"Test '{test_name}' uses {action} but no managed server is configured "
                "(use --server-command)"
            )
        return self.managed_server

    def _require_server_dir(self, action: str, test_name: str) -> str:
        if self.server_dir is None:
            raise ConformanceAssertionError(
                f"Test '{test_name}' uses {action} but no server directory is configured "
                "(use --moo-server-dir)"
            )
        return self.server_dir

    def _execute_restart_server(self, restart: RestartServer, test_name: str) -> None:
        """Restart managed server and reconnect transport to the same user."""
        server = self._require_managed_server("restart_server", test_name)
        current_user = self._current_user()
        self.transport.disconnect()
        db_path = (self._active_server_db_path or server.db_path) if restart.reset_db else None
        from_checkpoint = restart.checkpoint_timeout_ms is not None
        try:
            server.restart(
                db_path=db_path,
                down_ms=restart.down_ms,
                checkpoint_timeout_ms=restart.checkpoint_timeout_ms,
                checkpoint_boundary=self._file_boundary if from_checkpoint else None,
                ignore_sighup=restart.ignore_sighup,
                arguments=restart.arguments,
            )
        except RestartCommandError:
            # No server is running; the next test relaunches from a fresh database.
            self._server_exited = True
            raise
        self._adopt_process_boundary(server)
        self._server_exited = False

        # Update transport endpoint in case a dynamic port changed.
        self.transport.host = server.host
        self.transport.port = server.port

        if restart.wait_ms > 0:
            time.sleep(restart.wait_ms / 1000.0)

        try:
            self.transport.connect(current_user)
        except Exception as exc:
            # The restart command's server can open its port and then exit on
            # the database it loaded; report that, not the socket error.
            failure = server.restart_command_exit()
            if isinstance(failure, RestartCommandError):
                self._server_exited = True
                raise failure from exc
            raise

    def _execute_chmod(self, chmod: Chmod, test_name: str) -> None:
        change_mode(self._require_server_dir("chmod", test_name), chmod.path, chmod.mode)

    def _execute_write_stdin(self, text: str, test_name: str) -> None:
        """Write text to the managed server process stdin."""
        server = self._require_managed_server("write_stdin", test_name)
        try:
            server.write_stdin(text)
        except ManagedServerLifecycleError:
            raise
        except RuntimeError as exc:
            raise ConformanceAssertionError(
                f"Test '{test_name}' write_stdin failed: {exc}"
            ) from exc

    def _execute_wait_for_server_exit(self, expectation: WaitForServerExit, test_name: str) -> None:
        """Observe natural exit and assert an exact code or portable termination."""
        server = self._require_managed_server("wait_for_server_exit", test_name)
        context = f"Test '{test_name}' wait_for_server_exit"
        try:
            exit_code = server.wait_for_exit(expectation.timeout_ms)
        except (RuntimeError, TimeoutError) as exc:
            raise ConformanceAssertionError(f"{context} failed: {exc}") from exc
        self.transport.disconnect()
        self._server_exited = True
        self._adopt_process_boundary(server)
        if expectation.exit_code is not None and exit_code != expectation.exit_code:
            raise ConformanceAssertionError(
                f"{context} expected exit code {expectation.exit_code}, got {exit_code}"
            )
        if expectation.termination is not None:
            if normalize_process_termination(exit_code) != expectation.termination:
                raise ConformanceAssertionError(
                    f"{context} expected termination {expectation.termination!r}, "
                    f"got unrecognized process status {exit_code}"
                )

    def _execute_assert_log(self, assertion: LogAssertion, test_name: str) -> None:
        """Verify text in the log written since the test's log boundary."""
        if self.log_file_path is None:
            raise ConformanceAssertionError(
                f"Test '{test_name}' uses assert_log but no log file is configured "
                f"(use --moo-log-file)"
            )
        deadline = time.monotonic() + assertion.timeout_ms / 1000.0
        while True:
            content = self._read_log_since_offset()
            failure = _log_failure(assertion, content)
            if failure is None:
                return
            if time.monotonic() >= deadline:
                raise ConformanceAssertionError(
                    f"Test '{test_name}' assert_log: {failure} in new log entries.\n"
                    f"Log content since test start:\n{excerpt(content)}"
                )
            time.sleep(POLL_INTERVAL)

    def _execute_assert_file(self, assertion: FileAssertion, test_name: str) -> None:
        """Verify a file, waiting up to ``timeout_ms`` for it to appear and match."""
        server_dir = self._require_server_dir("assert_file", test_name)
        deadline = time.monotonic() + assertion.timeout_ms / 1000.0
        while True:
            failure = self._file_failure(server_dir, assertion, f"Test '{test_name}' assert_file")
            if failure is None:
                return
            if time.monotonic() >= deadline:
                raise failure
            time.sleep(min(POLL_INTERVAL, max(0.0, deadline - time.monotonic())))

    def _file_failure(
        self, server_dir: str, assertion: FileAssertion, context: str
    ) -> ConformanceAssertionError | None:
        """Return the failure that waiting could still resolve, or None on success.

        Raises:
            ConformanceAssertionError: If the path is unsafe, or the file exists
                and must not
        """
        try:
            descriptor, relative_path = open_confined_file(server_dir, assertion.path, context)
        except FileNotFoundError:
            if not assertion.exists:
                return None
            return ConformanceAssertionError(
                f"{context}: expected file {assertion.path!r} to exist but it does not"
            )
        except OSError as exc:
            return ConformanceAssertionError(f"{context}: could not open {assertion.path!r}: {exc}")
        try:
            if not assertion.exists:
                raise ConformanceAssertionError(
                    f"{context}: expected file {assertion.path!r} to NOT exist but it does"
                )
            try:
                data, signature = read_stable_file(descriptor, assertion.path, context)
                boundary = self._file_boundary.get(relative_path)
                # Windows may finalize creation-time metadata lazily after
                # close; identity, size, and mtime are the freshness proof.
                if boundary is not None and boundary[:4] == signature[:4]:
                    raise ConformanceAssertionError(
                        f"{context}: {assertion.path!r} predates "
                        "the current managed launch/test evidence boundary"
                    )
                verify_file_content(data, assertion, self.server_db_dir, context)
            except ConformanceAssertionError as exc:
                return exc
            return None
        finally:
            os.close(descriptor)

    def _execute_predicate(self, code: str) -> ExecutionResult:
        self._ensure_transport_connected()
        return self.transport.execute(code)


def _needs_transport(test: MooTestCase) -> bool:
    """Whether a test runs anything over the transport or needs a login."""
    return (
        test.code is not None
        or test.statement is not None
        or test.verb is not None
        or any(step.action in TRANSPORT_ACTIONS for step in [*test.steps, *test.cleanup])
    )


def _declared_expectations(expect: Expectation) -> set[str]:
    """The fields an expectation sets."""
    return {name for name in EXPECTATION_FIELDS if getattr(expect, name) is not None}


def _check_step_expectation(step: TestStep, test_name: str) -> None:
    """Reject an expectation that the step's action cannot answer.

    The schema rejects the same in YAML; this covers steps built in Python.
    """
    if step.expect is None:
        return
    declared = _declared_expectations(step.expect)
    if step.action in RESULT_ACTIONS:
        if "output" in declared:
            raise ConformanceAssertionError(
                f"Test '{test_name}' {step.action} does not support output expectations"
            )
    elif step.action in OUTPUT_ACTIONS:
        if declared != {"output"}:
            raise ConformanceAssertionError(
                f"Test '{test_name}' {step.action} only supports an output expectation"
            )
    else:
        raise ConformanceAssertionError(
            f"Test '{test_name}' {step.action} does not produce an expectation result"
        )


def _record_output(
    step: TestStep, lines: list[str], description: str, context: _StepContext
) -> None:
    """Capture the lines a step read and check its output expectation."""
    if step.capture:
        context.variables[step.capture] = lines
    if step.expect is not None and step.expect.output is not None:
        verify_output(step.expect.output, lines, description)


def _expected_output(step: TestStep) -> OutputPredicate | None:
    """Return a predicate telling a raw read its expected output has arrived."""
    if step.expect is None or step.expect.output is None:
        return None
    expected = step.expect.output

    def satisfied(lines: list[str]) -> bool:
        try:
            verify_output(expected, lines, "raw read")
        except ConformanceAssertionError:
            return False
        return True

    return satisfied


def _as_program(code: str) -> str:
    """Make a ``run`` step's code a program: a bare expression is returned."""
    stripped = code.strip()
    if "return " in stripped or stripped.startswith(("return", "if", "for", "while", "try")):
        return force_statement_mode(code)
    return f"return {stripped}" if stripped.endswith(";") else f"return {stripped};"


def _log_failure(assertion: LogAssertion, content: str) -> str | None:
    """What a log lacks, or holds and must not, or None when the assertion is met."""
    if assertion.contains is not None and assertion.contains not in content:
        return f"expected log to contain {assertion.contains!r}, but it was not found"
    if assertion.contains_any is not None and not any(
        text in content for text in assertion.contains_any
    ):
        return f"expected one of {assertion.contains_any!r}, but none was found"
    if assertion.not_contains is not None and assertion.not_contains in content:
        return f"expected log to NOT contain {assertion.not_contains!r}, but it was found"
    return None
