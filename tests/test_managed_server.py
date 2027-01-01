import builtins
import os
import socket
import stat
import subprocess
import sys
import time
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest

from moo_conformance.expectations import ConformanceAssertionError
from moo_conformance.plugin import _load_login_script
from moo_conformance.runner import YamlTestRunner
from moo_conformance.schema import (
    FileAssertion,
    LogAssertion,
    MooTestCase,
    MooTestSuite,
    Requirements,
    RestartServer,
    SetupTeardown,
    SuspendedTaskAssertion,
    WaitForServerExit,
)
from moo_conformance.schema import (
    TestStep as MooTestStep,
)
from moo_conformance.server import (
    ManagedServer,
    ManagedServerLifecycleError,
    normalize_process_termination,
    port_is_bindable,
    snapshot_regular_files,
)
from moo_conformance.transport import SocketTransport


class _FakeProcess:
    def __init__(self):
        self.returncode = None
        self.stdin = BytesIO()

    def poll(self):
        return None

    def terminate(self):
        self.returncode = 0

    def wait(self, timeout=None):
        return 0


def test_port_wait_polls_a_starting_server_at_a_short_interval(monkeypatch):
    attempts = []
    sleeps = []

    class RefusingTwiceSocket:
        def __init__(self, *args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def settimeout(self, timeout):
            pass

        def connect(self, address):
            attempts.append(address)
            if len(attempts) <= 2:
                raise ConnectionRefusedError

    monkeypatch.setattr("moo_conformance.server.socket.socket", RefusingTwiceSocket)
    monkeypatch.setattr("moo_conformance.server.time.sleep", sleeps.append)
    server = ManagedServer("fake-server {db} {port}", Path("unused.db"), port=17777)
    server._port = 17777
    server._process = _FakeProcess()

    server._wait_for_port(timeout=30.0)

    assert len(attempts) == 3
    assert len(sleeps) == 2
    assert all(0 < interval <= 0.05 for interval in sleeps)


def test_restart_preserves_db_and_records_fresh_process_log_boundary(
    monkeypatch, tmp_path: Path
):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")

    created = []

    def fake_popen(*args, **kwargs):
        created.append((args, kwargs))
        return _FakeProcess()

    monkeypatch.setattr("moo_conformance.server.subprocess.Popen", fake_popen)
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer("fake-server {db} {port}", baseline)
    server.start()
    assert server.process_log_offset == 0
    assert "baseline.db" in server.process_file_snapshot

    assert server._db_copy_path is not None
    assert server._db_copy_path.read_text(encoding="utf-8") == "baseline"

    server._db_copy_path.write_text("checkpointed", encoding="utf-8")
    assert server._log_file is not None
    server._log_file.write("old-process-marker\n")
    server._log_file.flush()
    previous_log_size = os.path.getsize(server.log_path)
    server.restart()

    assert server._db_copy_path.read_text(encoding="utf-8") == "checkpointed"
    assert len(created) == 2
    assert server.process_log_offset == previous_log_size
    assert server.process_file_snapshot["baseline.db"][2] == len("checkpointed")


def test_reserved_fixture_ports_are_visible_before_launch_and_stable_across_restart(
    monkeypatch, tmp_path: Path,
):
    baseline = tmp_path / "baseline.db"
    baseline.touch()
    launches = []

    def fake_popen(argv, **kwargs):
        launches.append(argv)
        process = _FakeProcess()
        process.pid = 1
        return process

    monkeypatch.setattr("moo_conformance.server.subprocess.Popen", fake_popen)
    monkeypatch.setattr("moo_conformance.server.subprocess.run", lambda *args, **kwargs: None)
    server = ManagedServer(
        "fake-server {port} --fixtures={fixture_ports}", baseline, fixture_port_count=2,
    )
    try:
        server.start(wait_for_port=False)
        ports = [int(port) for port in launches[0][2].split("=", 1)[1].split(",")]
        assert len(set(ports)) == 2
        assert server.port not in ports
        assert not any(port_is_bindable(port) for port in ports)

        taken = server.take_fixture_port()
        assert taken == ports[0]
        assert port_is_bindable(taken)

        monkeypatch.setattr(ManagedServer, "_wait_for_port_release", lambda *args, **kwargs: None)
        server.restart(wait_for_port=False)
        assert launches[1][2] == launches[0][2]
        assert not port_is_bindable(ports[1])
        assert server.take_fixture_port() == ports[1]
        with pytest.raises(RuntimeError, match="No reserved managed fixture port"):
            server.take_fixture_port()
    finally:
        server.stop()


def _listening_socket() -> socket.socket:
    """Listen like ToastStunt: SO_REUSEADDR, bound to 127.0.0.1."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    return listener


_POSIX_ONLY = pytest.mark.skipif(
    os.name != "posix", reason="forked children inherit listeners only on POSIX"
)


@_POSIX_ONLY
def test_restart_waits_for_forked_child_to_release_port_before_launch(
    monkeypatch, tmp_path: Path
):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")
    # Stands in for a checkpointer child that inherited the old server's
    # listening socket and outlives the server process itself.
    child_listener = _listening_socket()
    port = child_listener.getsockname()[1]
    events = []

    def fake_popen(*args, **kwargs):
        events.append("launch")
        return _FakeProcess()

    def release_port(interval):
        # The restart found the port still bound and is about to look again.
        if "release" not in events:
            events.append("release")
            child_listener.close()

    monkeypatch.setattr("moo_conformance.server.subprocess.Popen", fake_popen)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer("fake-server {db} {port}", baseline, port=port)
    server.start()
    monkeypatch.setattr("moo_conformance.server.time.sleep", release_port)
    try:
        server.restart()
    finally:
        child_listener.close()
        server.stop()

    assert events == ["launch", "release", "launch"]


@_POSIX_ONLY
def test_port_release_wait_fails_with_lifecycle_error_while_port_stays_bound():
    child_listener = _listening_socket()
    try:
        port = child_listener.getsockname()[1]
        server = ManagedServer("fake-server {db} {port}", Path("unused.db"), port=port)
        server._port = port

        with pytest.raises(ManagedServerLifecycleError, match=f"port {port} was still bound"):
            server._wait_for_port_release(timeout=0.2)
    finally:
        child_listener.close()


def _publish_ephemeral_range(monkeypatch, tmp_path: Path, text: str) -> None:
    port_range = tmp_path / "ip_local_port_range"
    port_range.write_text(text, encoding="utf-8")
    monkeypatch.setattr(
        "moo_conformance.server.EPHEMERAL_PORT_RANGE_PATH", str(port_range), raising=False
    )


def test_managed_server_port_lies_outside_the_kernel_ephemeral_range(
    monkeypatch, tmp_path: Path
):
    # The harness does not hold a picked port until the server binds it. In
    # barn CI job 136750729168 a port from bind(0) was taken by another
    # process between a restart's old and new server. The kernel hands its
    # ephemeral range to every bind(0) and connect() on the machine.
    _publish_ephemeral_range(monkeypatch, tmp_path, "1024\t65000\n")
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")
    monkeypatch.setattr(
        "moo_conformance.server.subprocess.Popen", lambda *args, **kwargs: _FakeProcess()
    )
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer("fake-server {db} {port}", baseline)
    server.start()
    try:
        assert 65000 < server.port <= 65535
    finally:
        server.stop()


@pytest.mark.skipif(not Path("/proc/net/tcp").exists(), reason="reads Linux /proc/net/tcp")
def test_restart_server_exit_names_the_process_holding_its_port():
    # In barn CI job 136750729168 the restarted server exited on "address
    # already in use" and nothing recorded which process held the port.
    holder = _listening_socket()
    try:
        port = holder.getsockname()[1]
        server = ManagedServer("fake-server {db} {port}", Path("unused.db"), port=port)
        server._port = port
        server._on_restart_command = True
        exited = _FakeProcess()
        exited.wait = lambda timeout=None: 1  # type: ignore[method-assign]
        server._process = exited

        failure = server.restart_command_exit(timeout=0)

        assert failure is not None
        assert f"Sockets on port {port} after the server exited:" in str(failure)
        assert f"LISTEN uid {os.getuid()} pid {os.getpid()}: " in str(failure)
    finally:
        holder.close()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux abstract socket namespace")
def test_managed_server_keeps_port_while_stopped_for_restart(monkeypatch):
    # Barn job 159383105502 lost 10957 between the release probe and bind.
    # Give both sessions the same candidates, with no TCP listener running.
    from moo_conformance.server import find_free_port

    first = ManagedServer("fake {port}", Path("unused.db"))
    second = ManagedServer("fake {port}", Path("unused.db"))
    monkeypatch.setattr("moo_conformance.server._ephemeral_port_range", lambda: (32768, 60999))
    monkeypatch.setattr("moo_conformance.server.random.sample", lambda pool, k: range(10957, 11057))
    try:
        port = first._find_free_port()
        first.stop(preserve_temp=True)
        assert second._find_free_port() != port
        assert find_free_port() != port
        first.stop()
        assert find_free_port() == port
    finally:
        first.stop()
        second.stop()


def test_allocate_port_step_port_lies_outside_the_kernel_ephemeral_range(
    monkeypatch, tmp_path: Path
):
    # allocate_port (runner.py) captures a port a test's listen() binds later.
    from moo_conformance.server import find_free_port

    _publish_ephemeral_range(monkeypatch, tmp_path, "1024\t65000\n")
    assert 65000 < find_free_port() <= 65535


def test_restart_adopts_checkpoint_before_shutdown_can_overwrite_output(
    monkeypatch, tmp_path: Path
):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")

    class _ShutdownDumpProcess(_FakeProcess):
        def __init__(self, dump_path: Path):
            super().__init__()
            self.dump_path = dump_path

        def terminate(self):
            self.dump_path.write_text("shutdown dump", encoding="utf-8")
            super().terminate()

    def fake_popen(command, **kwargs):
        return _ShutdownDumpProcess(Path(command[2]))

    monkeypatch.setattr("moo_conformance.server.subprocess.Popen", fake_popen)
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer("fake-server {db} {db}.out {port}", baseline)
    server.start()

    assert server._db_copy_path is not None
    checkpoint_output = Path(str(server._db_copy_path) + ".out")
    checkpoint_output.write_text("requested checkpoint", encoding="utf-8")

    server.restart()

    assert server._db_copy_path.read_text(encoding="utf-8") == "requested checkpoint"
    assert not checkpoint_output.exists()


def test_failed_database_restart_preserves_previous_runner_cache(tmp_path: Path):
    default_db = tmp_path / "default.db"
    selected_db = tmp_path / "selected.db"
    default_db.write_text("default", encoding="utf-8")
    selected_db.write_text("selected", encoding="utf-8")

    transport = Mock()
    transport.sock = object()
    server = Mock()
    server.default_db_path = default_db
    server.db_path = default_db

    def fail_restart(**_kwargs) -> None:
        server.db_path = selected_db
        raise ManagedServerLifecycleError("database copy failed")

    server.restart.side_effect = fail_restart
    runner = YamlTestRunner(
        transport,
        managed_server=server,
        server_db_dir=str(tmp_path),
    )
    suite = MooTestSuite(
        name="selected",
        server_db=selected_db.name,
        tests=[MooTestCase(name="case", code="return 1;")],
    )

    with pytest.raises(ManagedServerLifecycleError, match="database copy failed"):
        runner.prepare_suite_environment(suite)
    with pytest.raises(ManagedServerLifecycleError, match="database copy failed"):
        runner.prepare_suite_environment(suite)

    assert runner._active_server_db_path == default_db
    assert server.restart.call_count == 2


def test_missing_database_fixture_fails_before_disconnect(tmp_path: Path):
    default_db = tmp_path / "default.db"
    default_db.write_text("default", encoding="utf-8")

    transport = Mock()
    transport.sock = object()
    server = Mock()
    server.default_db_path = default_db
    server.db_path = default_db
    runner = YamlTestRunner(
        transport,
        managed_server=server,
        server_db_dir=str(tmp_path),
    )
    suite = MooTestSuite(
        name="missing",
        server_db="missing.db",
        tests=[MooTestCase(name="case", code="return 1;")],
    )

    with pytest.raises(ManagedServerLifecycleError, match="missing.db"):
        runner.prepare_suite_environment(suite)

    transport.disconnect.assert_not_called()
    server.restart.assert_not_called()


def test_cached_database_requires_live_server_before_transport_connect(tmp_path: Path):
    default_db = tmp_path / "default.db"
    default_db.write_text("default", encoding="utf-8")

    transport = Mock()
    transport.sock = None
    server = Mock()
    server.default_db_path = default_db
    server.db_path = default_db
    server.require_transport.side_effect = ManagedServerLifecycleError(
        "server exited",
        returncode=17,
        log_tail="root failure",
    )
    runner = YamlTestRunner(transport, managed_server=server)
    suite = MooTestSuite(
        name="default",
        tests=[MooTestCase(name="case", code="return 1;")],
    )

    with pytest.raises(ManagedServerLifecycleError, match="server exited"):
        runner.prepare_suite_environment(suite)

    assert runner._active_server_db_path is None
    transport.connect.assert_not_called()


def test_failed_restart_preserves_managed_server_database_state(monkeypatch, tmp_path: Path):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")

    monkeypatch.setattr(
        "moo_conformance.server.subprocess.Popen", lambda *args, **kwargs: _FakeProcess()
    )
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer("fake-server {db} {port}", baseline)
    server.start()
    original_copy = server._db_copy_path
    assert original_copy is not None

    with pytest.raises(ManagedServerLifecycleError, match="missing.db"):
        server.restart(db_path=tmp_path / "missing.db")

    assert server.db_path == baseline
    assert server._db_copy_path == original_copy
    assert original_copy.read_text(encoding="utf-8") == "baseline"


def test_failed_same_name_database_switch_restores_working_copy(monkeypatch, tmp_path: Path):
    first_source = tmp_path / "first" / "shared.db"
    second_source = tmp_path / "second" / "shared.db"
    first_source.parent.mkdir()
    second_source.parent.mkdir()
    first_source.write_text("first database", encoding="utf-8")
    second_source.write_text("second database", encoding="utf-8")

    launches = 0

    def fake_popen(*args, **kwargs):
        nonlocal launches
        launches += 1
        if launches == 1:
            return _FakeProcess()
        raise OSError("second launch failed")

    monkeypatch.setattr("moo_conformance.server.subprocess.Popen", fake_popen)
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer("fake-server {db} {port}", first_source)
    server.start()
    original_copy = server._db_copy_path
    assert original_copy is not None

    with pytest.raises(ManagedServerLifecycleError, match="second launch failed"):
        server.restart(db_path=second_source)

    assert server.db_path == first_source
    assert server._db_copy_path == original_copy
    assert original_copy.read_text(encoding="utf-8") == "first database"


def test_expected_exit_becomes_failure_only_when_transport_is_required(
    monkeypatch, tmp_path: Path
):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")

    class _ExitedProcess(_FakeProcess):
        def __init__(self):
            super().__init__()
            self.returncode = 17

        def poll(self):
            return self.returncode

        def terminate(self):
            pass

    process = _ExitedProcess()

    def fake_popen(*args, **kwargs):
        kwargs["stdout"].write("early output\nfinal diagnostic\n")
        kwargs["stdout"].flush()
        return process

    monkeypatch.setattr("moo_conformance.server.subprocess.Popen", fake_popen)
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)

    server = ManagedServer("fake-server {db} {port}", baseline)
    server.start(wait_for_port=False)

    with pytest.raises(ManagedServerLifecycleError) as first:
        server.require_transport()

    process.returncode = 99
    assert server.log_path is not None
    Path(server.log_path).write_text("replacement output", encoding="utf-8")

    with pytest.raises(ManagedServerLifecycleError) as repeated:
        server.require_transport()

    assert first.value is repeated.value
    assert first.value.returncode == 17
    assert "final diagnostic" in first.value.log_tail
    assert "replacement output" not in first.value.log_tail


def test_write_stdin_latches_exited_process_as_lifecycle_failure(monkeypatch, tmp_path: Path):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")

    class _ExitedProcess(_FakeProcess):
        def poll(self):
            return self.returncode

    process = _ExitedProcess()
    monkeypatch.setattr("moo_conformance.server.subprocess.Popen", lambda *a, **kw: process)
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer("fake-server {db} {port}", baseline)
    server.start()
    assert server._log_file is not None
    server._log_file.write("stdin root failure\n")
    server._log_file.flush()
    process.returncode = 23

    with pytest.raises(ManagedServerLifecycleError) as first:
        server.write_stdin("payload\n")
    with pytest.raises(ManagedServerLifecycleError) as repeated:
        server.require_transport()

    assert first.value is repeated.value
    assert first.value.returncode == 23
    assert "stdin root failure" in first.value.log_tail


def test_runner_preserves_write_stdin_lifecycle_error() -> None:
    failure = ManagedServerLifecycleError("server exited", returncode=23)
    server = Mock()
    server.write_stdin.side_effect = failure
    runner = YamlTestRunner(Mock(), managed_server=server)

    with pytest.raises(ManagedServerLifecycleError) as raised:
        runner._execute_write_stdin("payload\n", "stdin-case")

    assert raised.value is failure


def test_server_log_tail_reads_only_bounded_suffix(monkeypatch, tmp_path: Path):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")

    monkeypatch.setattr(
        "moo_conformance.server.subprocess.Popen", lambda *args, **kwargs: _FakeProcess()
    )
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer("fake-server {db} {port}", baseline)
    server.start()
    assert server._log_file is not None
    server._log_file.write("discarded\n" * 2000 + "retained tail\n")
    server._log_file.flush()
    assert server.log_path is not None

    real_open = builtins.open
    read_sizes: list[int] = []

    class GuardedBinaryReader:
        def __init__(self, raw):
            self.raw = raw

        def __enter__(self):
            self.raw.__enter__()
            return self

        def __exit__(self, *args):
            return self.raw.__exit__(*args)

        def seek(self, *args):
            return self.raw.seek(*args)

        def tell(self):
            return self.raw.tell()

        def read(self, size=-1):
            assert 0 <= size <= 8192
            read_sizes.append(size)
            return self.raw.read(size)

    def guarded_open(path, mode="r", *args, **kwargs):
        if os.fspath(path) == server.log_path:
            assert mode == "rb"
            return GuardedBinaryReader(real_open(path, mode, *args, **kwargs))
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded_open)

    tail = server._read_log_tail()

    assert tail.splitlines()[-1] == "retained tail"
    assert len(tail.encode("utf-8")) <= 8192
    assert read_sizes == [8192]


def test_restart_waits_before_transport_reconnect(monkeypatch):
    events = []
    transport = Mock()
    transport.current_user = "wizard"
    transport.disconnect.side_effect = lambda: events.append("disconnect")
    transport.connect.side_effect = lambda user: events.append(("connect", user))
    server = Mock()
    server.host = "localhost"
    server.port = 17777
    server.process_log_offset = 41
    server.process_file_snapshot = {}
    server.restart.side_effect = lambda *, down_ms, **_kwargs: events.append(("restart", down_ms))
    monkeypatch.setattr(
        "moo_conformance.runner.time.sleep",
        lambda seconds: events.append(("sleep", seconds)),
    )

    runner = YamlTestRunner(transport, managed_server=server)
    runner._execute_restart_server(RestartServer(wait_ms=500, down_ms=250), "restart")

    assert events == [
        "disconnect",
        ("restart", 250),
        ("sleep", 0.5),
        ("connect", "wizard"),
    ]
    assert runner._log_offset == 41


def test_wait_for_server_exit_accepts_exact_natural_exit_code():
    transport = Mock()
    server = Mock()
    server.wait_for_exit.return_value = 0
    server.process_log_offset = 37
    server.process_file_snapshot = {}
    runner = YamlTestRunner(transport, managed_server=server)
    runner._log_offset = 99

    runner._execute_wait_for_server_exit(
        WaitForServerExit(timeout_ms=2500, exit_code=0), "natural-exit"
    )

    server.wait_for_exit.assert_called_once_with(2500)
    transport.disconnect.assert_called_once_with()
    server.stop.assert_not_called()
    assert runner._log_offset == 37


def test_wait_for_server_exit_fails_on_timeout_without_stopping_process():
    transport = Mock()
    server = Mock()
    server.wait_for_exit.side_effect = TimeoutError("still running")
    server.process_log_offset = 37
    server.process_file_snapshot = {}
    runner = YamlTestRunner(transport, managed_server=server)

    with pytest.raises(ConformanceAssertionError, match="still running"):
        runner._execute_wait_for_server_exit(
            WaitForServerExit(timeout_ms=2500, exit_code=0), "hung-exit"
        )

    server.stop.assert_not_called()
    transport.disconnect.assert_not_called()


def test_wait_for_server_exit_fails_on_wrong_exit_code():
    transport = Mock()
    server = Mock()
    server.wait_for_exit.return_value = 7
    server.process_log_offset = 37
    server.process_file_snapshot = {}
    runner = YamlTestRunner(transport, managed_server=server)

    with pytest.raises(ConformanceAssertionError, match="expected exit code 0, got 7"):
        runner._execute_wait_for_server_exit(
            WaitForServerExit(timeout_ms=2500, exit_code=0), "wrong-exit"
        )

    server.stop.assert_not_called()


def test_cleanup_cannot_turn_wait_for_server_exit_timeout_into_pass():
    transport = Mock()
    transport.sock = object()
    transport.current_user = "wizard"
    server = Mock()
    server.wait_for_exit.side_effect = TimeoutError("still running")
    server.process_log_offset = 37
    runner = YamlTestRunner(transport, managed_server=server)
    test = MooTestCase(
        name="timeout-with-cleanup",
        permission="wizard",
        steps=[
            MooTestStep(
                wait_for_server_exit=WaitForServerExit(timeout_ms=2500, exit_code=0)
            )
        ],
        cleanup=[MooTestStep(run="return 0;")],
    )

    with pytest.raises(ConformanceAssertionError, match="still running"):
        runner.run_test(test)

    transport.execute.assert_called_once_with("return 0;")
    server.stop.assert_not_called()


def test_successful_natural_exit_skips_cleanup_without_reconnect_or_delay(monkeypatch):
    transport = Mock()
    transport.sock = object()
    server = Mock()
    server.wait_for_exit.return_value = 0
    server.process_log_offset = 0
    server.process_file_snapshot = {}
    sleep = Mock()
    monkeypatch.setattr("moo_conformance.runner.time.sleep", sleep)
    runner = YamlTestRunner(transport, managed_server=server)
    test = MooTestCase(
        name="terminal-exit-cleanup",
        steps=[
            MooTestStep(
                wait_for_server_exit=WaitForServerExit(timeout_ms=2500, exit_code=0)
            )
        ],
        cleanup=[MooTestStep(run="return 0;")],
    )

    runner.run_test(test)

    transport.connect.assert_not_called()
    transport.execute.assert_not_called()
    sleep.assert_not_called()


def test_successful_natural_exit_skips_teardown_without_reconnect_or_delay(monkeypatch):
    transport = Mock()
    transport.sock = object()
    server = Mock()
    server.wait_for_exit.return_value = 0
    server.process_log_offset = 0
    server.process_file_snapshot = {}
    sleep = Mock()
    monkeypatch.setattr("moo_conformance.runner.time.sleep", sleep)
    runner = YamlTestRunner(transport, managed_server=server)
    test = MooTestCase(
        name="terminal-exit-teardown",
        steps=[
            MooTestStep(
                wait_for_server_exit=WaitForServerExit(timeout_ms=2500, exit_code=0)
            )
        ],
        teardown=SetupTeardown(code="return 0;"),
    )

    runner.run_test(test)

    transport.connect.assert_not_called()
    transport.execute.assert_not_called()
    sleep.assert_not_called()


def test_successful_natural_exit_skips_suite_teardown_without_reconnect():
    transport = Mock()
    transport.sock = None
    server = Mock()
    server.wait_for_exit.return_value = 0
    server.process_log_offset = 0
    server.process_file_snapshot = {}
    runner = YamlTestRunner(transport, managed_server=server)
    runner._execute_wait_for_server_exit(
        WaitForServerExit(timeout_ms=2500, exit_code=0), "terminal-suite"
    )
    suite = MooTestSuite(
        name="terminal-suite",
        teardown=SetupTeardown(code="return 0;"),
    )

    runner.run_suite_teardown(suite)

    transport.connect.assert_not_called()
    transport.execute.assert_not_called()


def test_terminal_exit_runtime_rejects_non_evidence_step_without_delay(monkeypatch):
    transport = Mock()
    transport.sock = object()
    server = Mock()
    server.wait_for_exit.return_value = 0
    server.process_log_offset = 0
    server.process_file_snapshot = {}
    sleep = Mock()
    monkeypatch.setattr("moo_conformance.runner.time.sleep", sleep)
    runner = YamlTestRunner(transport, managed_server=server)
    test = MooTestCase(
        name="terminal-runtime",
        steps=[
            MooTestStep(
                wait_for_server_exit=WaitForServerExit(timeout_ms=2500, exit_code=0)
            ),
            MooTestStep(wait=500),
        ],
    )

    with pytest.raises(ConformanceAssertionError, match="only assert_log or assert_file"):
        runner.run_test(test)

    transport.connect.assert_not_called()
    sleep.assert_not_called()


def test_normalize_process_termination_accepts_linux_direct_sigabrt():
    assert (
        normalize_process_termination(-6, "posix", abort_signal_number=6)
        == "abort"
    )


def test_normalize_process_termination_accepts_windows_crt_abort_status():
    assert normalize_process_termination(3, "nt") == "abort"


@pytest.mark.parametrize(
    ("returncode", "platform_name"),
    [
        (1, "posix"),
        (3, "posix"),
        (-15, "posix"),
        (134, "posix"),
        (134, "nt"),
        (7, "nt"),
    ],
    ids=[
        "ordinary-exit",
        "posix-code-3-is-not-windows-abort",
        "unknown-signal",
        "ambiguous-wrapper-or-ordinary-exit",
        "wrapper-status-not-windows-abort",
        "ordinary-windows-code",
    ],
)
def test_normalize_process_termination_rejects_other_nonzero_statuses(
    returncode: int, platform_name: str
):
    assert (
        normalize_process_termination(
            returncode, platform_name, abort_signal_number=6
        )
        is None
    )


@pytest.mark.parametrize("status", [7, 134], ids=["ordinary-code", "ambiguous-134"])
def test_wait_for_server_exit_rejects_ordinary_code_as_abort(status: int):
    transport = Mock()
    server = Mock()
    server.wait_for_exit.return_value = status
    server.process_log_offset = 37
    server.process_file_snapshot = {}
    runner = YamlTestRunner(transport, managed_server=server)

    with pytest.raises(
        ConformanceAssertionError, match=rf"expected termination 'abort'.*status {status}"
    ):
        runner._execute_wait_for_server_exit(
            WaitForServerExit(timeout_ms=2500, termination="abort"),
            "ordinary-nonzero",
        )

    server.stop.assert_not_called()


@pytest.mark.parametrize("predicate", ["contains", "contains_any"])
def test_post_exit_empty_output_rejects_stale_marker_from_previous_process(
    tmp_path: Path, predicate: str,
):
    old_output = "REUSED PROCESS MARKER\n"
    log_path = tmp_path / "server.log"
    log_path.write_text(old_output, encoding="utf-8")
    transport = Mock()
    server = Mock()
    server.wait_for_exit.return_value = 0
    server.process_log_offset = len(old_output.encode("utf-8"))
    server.process_file_snapshot = {}
    runner = YamlTestRunner(
        transport, log_file_path=str(log_path), managed_server=server
    )

    runner._execute_wait_for_server_exit(
        WaitForServerExit(timeout_ms=2500, exit_code=0), "empty-new-process"
    )

    assertion = (
        LogAssertion(contains="REUSED PROCESS MARKER") if predicate == "contains"
        else LogAssertion(contains_any=["OTHER DIAGNOSTIC", "REUSED PROCESS MARKER"])
    )
    with pytest.raises(ConformanceAssertionError, match="not found|none was found"):
        runner._execute_assert_log(
            assertion, "stale-marker"
        )


@pytest.mark.parametrize("predicate", ["contains", "contains_any"])
def test_post_exit_log_assertion_accepts_reused_marker_from_new_process(
    tmp_path: Path, predicate: str,
):
    marker = "REUSED PROCESS MARKER\n"
    log_path = tmp_path / "server.log"
    log_path.write_text(marker + marker, encoding="utf-8")
    transport = Mock()
    server = Mock()
    server.wait_for_exit.return_value = 0
    server.process_log_offset = len(marker.encode("utf-8"))
    server.process_file_snapshot = {}
    runner = YamlTestRunner(
        transport, log_file_path=str(log_path), managed_server=server
    )

    runner._execute_wait_for_server_exit(
        WaitForServerExit(timeout_ms=2500, exit_code=0), "new-process-marker"
    )
    assertion = (
        LogAssertion(contains="REUSED PROCESS MARKER") if predicate == "contains"
        else LogAssertion(contains_any=["OTHER DIAGNOSTIC", "REUSED PROCESS MARKER"])
    )
    runner._execute_assert_log(assertion, "reused-marker")


def test_assert_log_timeout_waits_for_text_written_later(monkeypatch, tmp_path: Path):
    log_path = tmp_path / "server.log"
    log_path.write_text("before\n", encoding="utf-8")
    runner = YamlTestRunner(Mock(), log_file_path=str(log_path))
    runner._log_offset = len("before\n")

    with pytest.raises(ConformanceAssertionError, match="not found"):
        runner._execute_assert_log(LogAssertion(contains="LATE MARKER"), "no-timeout")

    polls = []

    def write_on_second_poll(interval: float) -> None:
        polls.append(interval)
        if len(polls) == 2:
            with open(log_path, "a", encoding="utf-8") as log:
                log.write("LATE MARKER\n")

    monkeypatch.setattr("moo_conformance.runner.time.sleep", write_on_second_poll)
    runner._execute_assert_log(
        LogAssertion(contains="LATE MARKER", timeout_ms=10000), "with-timeout"
    )
    assert len(polls) == 2


def test_assert_log_timeout_reports_missing_text_at_its_deadline(monkeypatch, tmp_path: Path):
    log_path = tmp_path / "server.log"
    log_path.write_text("", encoding="utf-8")
    runner = YamlTestRunner(Mock(), log_file_path=str(log_path))
    runner._log_offset = 0

    clock = [100.0]

    def advance(interval: float) -> None:
        clock[0] += interval

    monkeypatch.setattr("moo_conformance.runner.time.monotonic", lambda: clock[0])
    monkeypatch.setattr("moo_conformance.runner.time.sleep", advance)
    with pytest.raises(ConformanceAssertionError, match="none was found"):
        runner._execute_assert_log(
            LogAssertion(contains_any=["NEVER"], timeout_ms=300), "deadline"
        )
    assert clock[0] >= 100.3


def test_assert_file_byte_compare_rejects_false_positive_text_match(tmp_path: Path):
    server_dir = tmp_path / "server"
    fixture_dir = tmp_path / "fixtures"
    server_dir.mkdir()
    fixture_dir.mkdir()
    (server_dir / "out.db").write_bytes(b"1 suspended tasks\nmissing locals\n")
    (fixture_dir / "expected.db").write_bytes(b"1 suspended tasks\nexact WAIF ANON locals\n")
    runner = YamlTestRunner(
        Mock(), server_dir=str(server_dir), server_db_dir=str(fixture_dir)
    )

    with pytest.raises(ConformanceAssertionError, match="first mismatch offset"):
        runner._execute_assert_file(
            FileAssertion(
                path="out.db",
                contains="1 suspended tasks",
                equals_file="expected.db",
            ),
            "false-positive-task-count",
        )


def _suspended_dump(
    *, waif_owner: int = 3, anonymous_owner: int = 3, relocate_state: bool = False
) -> str:
    state_block = (
        "1 variables\nstate\n4\n2\n13\nc 0\n9\n"
        f"{waif_owner}\n0\n-1\n.\n12\n10\n0 rt_stack slots in use\n"
    )
    activation = "0 variables\n0 rt_stack slots in use\n" if relocate_state else state_block
    relocated = state_block if relocate_state else ""
    return (
        "** LambdaMOO Database, Format Version 17 **\n"
        "1 suspended tasks\n"
        f"{activation}"
        "0 interrupted tasks\n"
        f"{relocated}"
        "#10\n\n0\n"
        f"{anonymous_owner}\n"
        "1\n-1\n"
    )


def _suspended_expectation() -> SuspendedTaskAssertion:
    return SuspendedTaskAssertion(
        waif_class=9,
        waif_owner=3,
        anonymous_object=10,
        anonymous_owner=3,
    )


def test_assert_file_accepts_structural_suspended_task_roots(tmp_path: Path):
    server_dir = tmp_path / "server"
    server_dir.mkdir()
    (server_dir / "panic.db").write_text(_suspended_dump(), encoding="utf-8")
    runner = YamlTestRunner(Mock(), server_dir=str(server_dir))

    runner._execute_assert_file(
        FileAssertion(path="panic.db", suspended_task=_suspended_expectation()),
        "exact-suspended-live-roots",
    )


@pytest.mark.parametrize(
    "dump_text",
    [
        _suspended_dump(waif_owner=8),
        _suspended_dump(anonymous_owner=8),
        _suspended_dump(relocate_state=True),
    ],
    ids=["waif-owner-corrupt", "anonymous-owner-corrupt", "state-relocated"],
)
def test_assert_file_rejects_unscoped_or_corrupt_suspended_task_roots(
    tmp_path: Path, dump_text: str
):
    server_dir = tmp_path / "server"
    server_dir.mkdir()
    (server_dir / "panic.db").write_text(dump_text, encoding="utf-8")
    runner = YamlTestRunner(Mock(), server_dir=str(server_dir))

    with pytest.raises(ConformanceAssertionError):
        runner._execute_assert_file(
            FileAssertion(path="panic.db", suspended_task=_suspended_expectation()),
            "exact-suspended-live-roots",
        )


def test_assert_file_rejects_stale_preexisting_identical_output(tmp_path: Path):
    server_dir = tmp_path / "server"
    server_dir.mkdir()
    output = server_dir / "output.db"
    output.write_text("identical output", encoding="utf-8")
    runner = YamlTestRunner(Mock(), server_dir=str(server_dir))
    runner._snapshot_log_offset()

    with pytest.raises(ConformanceAssertionError, match="predates"):
        runner._execute_assert_file(
            FileAssertion(path="output.db", contains="identical output"),
            "stale-identical",
        )


def test_post_exit_file_assertion_uses_exact_process_launch_boundary(tmp_path: Path):
    server_dir = tmp_path / "server"
    server_dir.mkdir()
    (server_dir / "output.db").write_text("old identical output", encoding="utf-8")
    transport = Mock()
    server = Mock()
    server.wait_for_exit.return_value = 0
    server.process_log_offset = 0
    server.process_file_snapshot = snapshot_regular_files(server_dir)
    runner = YamlTestRunner(
        transport, server_dir=str(server_dir), managed_server=server
    )

    runner._execute_wait_for_server_exit(
        WaitForServerExit(timeout_ms=2500, exit_code=0), "process-boundary"
    )

    with pytest.raises(ConformanceAssertionError, match="predates"):
        runner._execute_assert_file(
            FileAssertion(path="output.db", contains="old identical output"),
            "process-boundary",
        )


def test_assert_file_accepts_fresh_stable_output(tmp_path: Path):
    server_dir = tmp_path / "server"
    server_dir.mkdir()
    runner = YamlTestRunner(Mock(), server_dir=str(server_dir))
    runner._snapshot_log_offset()
    (server_dir / "output.db").write_text("fresh output", encoding="utf-8")

    runner._execute_assert_file(
        FileAssertion(path="output.db", contains="fresh output"),
        "fresh-output",
    )


def test_assert_file_rejects_mutation_during_descriptor_read(monkeypatch, tmp_path: Path):
    server_dir = tmp_path / "server"
    server_dir.mkdir()
    output = server_dir / "output.db"
    output.write_bytes(b"partial")
    runner = YamlTestRunner(Mock(), server_dir=str(server_dir))
    real_read = os.read
    mutated = False

    def mutating_read(descriptor: int, size: int) -> bytes:
        nonlocal mutated
        chunk = real_read(descriptor, size)
        if chunk and not mutated:
            mutated = True
            with output.open("ab") as stream:
                stream.write(b" remainder")
        return chunk

    monkeypatch.setattr("moo_conformance.runner.os.read", mutating_read)

    with pytest.raises(ConformanceAssertionError, match="changed while being read"):
        runner._execute_assert_file(
            FileAssertion(path="output.db", contains="partial"),
            "partial-write",
        )


def test_assert_file_accepts_link_count_change_during_read(monkeypatch, tmp_path: Path):
    # Barn publishes a checkpoint by renaming it into place, then removes a
    # recovery hard link to the same inode; unlink() changes st_ctime only.
    server_dir = tmp_path / "server"
    server_dir.mkdir()
    output = server_dir / "output.db"
    output.write_bytes(b"complete")
    recovery_link = tmp_path / "recovery-next"
    os.link(output, recovery_link)
    runner = YamlTestRunner(Mock(), server_dir=str(server_dir))
    real_read = os.read
    unlinked = False

    def unlinking_read(descriptor: int, size: int) -> bytes:
        nonlocal unlinked
        chunk = real_read(descriptor, size)
        if chunk and not unlinked:
            unlinked = True
            time.sleep(0.02)  # step past the filesystem's coarse timestamp clock
            os.unlink(recovery_link)
        return chunk

    monkeypatch.setattr("moo_conformance.runner.os.read", unlinking_read)

    runner._execute_assert_file(
        FileAssertion(path="output.db", contains="complete"),
        "link-count-change",
    )
    assert unlinked


def test_assert_file_rejects_symlink_swap_during_open(monkeypatch, tmp_path: Path):
    server_dir = tmp_path / "server"
    server_dir.mkdir()
    target = server_dir / "output.db"
    target.write_text("inside", encoding="utf-8")
    outside = tmp_path / "outside.db"
    outside.write_text("outside", encoding="utf-8")
    try:
        probe = server_dir / "probe-link"
        probe.symlink_to(outside)
        probe.unlink()
    except OSError:
        pytest.skip("symlink creation is unavailable on this platform")

    runner = YamlTestRunner(Mock(), server_dir=str(server_dir))
    real_open = os.open
    swapped = False

    def swapping_open(path, flags, *args, **kwargs):
        nonlocal swapped
        if not swapped and os.path.normcase(os.fspath(path)) == os.path.normcase(str(target)):
            swapped = True
            target.unlink()
            target.symlink_to(outside)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr("moo_conformance.runner.os.open", swapping_open)

    with pytest.raises((ConformanceAssertionError, OSError)):
        runner._execute_assert_file(
            FileAssertion(path="output.db", contains="outside"),
            "symlink-swap",
        )


def test_assert_file_rejects_parent_path_escape(tmp_path: Path):
    server_dir = tmp_path / "server"
    server_dir.mkdir()
    (tmp_path / "outside.db").write_text("outside", encoding="utf-8")
    runner = YamlTestRunner(Mock(), server_dir=str(server_dir))

    with pytest.raises(ConformanceAssertionError, match="unsafe relative path"):
        runner._execute_assert_file(
            FileAssertion(path="../outside.db", contains="outside"),
            "parent-escape",
        )


def test_prepare_suite_environment_switches_database_before_reconnecting(tmp_path: Path):
    default_db = tmp_path / "default.db"
    selected_db = tmp_path / "selected.db"
    default_db.write_text("default", encoding="utf-8")
    selected_db.write_text("selected", encoding="utf-8")

    events: list[object] = []
    transport = Mock()
    transport.current_user = "wizard"
    transport.sock = object()

    def disconnect() -> None:
        events.append("disconnect")
        transport.sock = None

    def connect(user: str) -> None:
        events.append(("connect", user))
        transport.sock = object()

    def restart(**kwargs) -> None:
        events.append(("restart", kwargs))

    transport.disconnect.side_effect = disconnect
    transport.connect.side_effect = connect
    server = Mock()
    server.default_db_path = default_db
    server.db_path = default_db
    server.process_log_offset = 19
    server.process_file_snapshot = {}
    server.restart.side_effect = restart

    runner = YamlTestRunner(
        transport,
        managed_server=server,
        server_db_dir=str(tmp_path),
    )
    suite = MooTestSuite(
        name="selected",
        server_db=selected_db.name,
        tests=[MooTestCase(name="case", code="return 1;")],
    )

    runner.prepare_suite_environment(suite)

    assert events == [
        "disconnect",
        ("restart", {"db_path": selected_db, "wait_for_port": True}),
        ("connect", "wizard"),
    ]
    assert runner._process_log_boundary_pending is True
    runner._snapshot_log_offset()
    assert runner._log_offset == 19
    assert runner._process_log_boundary_pending is False


def test_prepare_exit_only_suite_does_not_connect(tmp_path: Path):
    default_db = tmp_path / "default.db"
    selected_db = tmp_path / "selected.db"
    default_db.write_text("default", encoding="utf-8")
    selected_db.write_text("selected", encoding="utf-8")

    transport = Mock()
    transport.current_user = "wizard"
    transport.sock = object()
    server = Mock()
    server.default_db_path = default_db
    server.db_path = default_db

    runner = YamlTestRunner(
        transport,
        managed_server=server,
        server_db_dir=str(tmp_path),
    )
    suite = MooTestSuite(
        name="exit-only",
        server_db=selected_db.name,
        tests=[MooTestCase(name="inspect-output")],
    )

    runner.prepare_suite_environment(suite)

    server.restart.assert_called_once_with(db_path=selected_db, wait_for_port=False)
    server.require_transport.assert_not_called()
    transport.connect.assert_not_called()


def test_prepare_exit_suite_starts_transport_before_server_requirements(tmp_path: Path):
    default_db = tmp_path / "default.db"
    selected_db = tmp_path / "selected.db"
    default_db.write_text("default", encoding="utf-8")
    selected_db.write_text("selected", encoding="utf-8")
    transport = Mock()
    transport.current_user = "wizard"
    transport.sock = None
    server = Mock()
    server.default_db_path = default_db
    server.db_path = default_db
    runner = YamlTestRunner(
        transport,
        managed_server=server,
        server_db_dir=str(tmp_path),
    )
    suite = MooTestSuite(
        name="exit-with-requirement",
        server_db=selected_db.name,
        requires=Requirements(builtins=["server_version"]),
        tests=[MooTestCase(name="inspect-output")],
    )

    runner.prepare_suite_environment(suite)

    server.restart.assert_called_once_with(db_path=selected_db, wait_for_port=True)
    transport.connect.assert_called_once_with("wizard")


def test_candidate_suite_server_db_cannot_escape_fixture_root(tmp_path: Path):
    runner = YamlTestRunner(
        Mock(),
        managed_server=Mock(),
        server_db_dir=str(tmp_path / "fixtures"),
    )
    suite = MooTestSuite(
        name="escape",
        server_db="../outside.db",
        tests=[MooTestCase(name="case", code="return 1;")],
    )

    with pytest.raises(ValueError, match="escapes the configured fixture directory"):
        runner.prepare_suite_environment(suite)


def test_candidate_suite_server_db_symlink_cannot_escape_candidate_anchor(tmp_path: Path):
    anchor = tmp_path / "candidate-data"
    fixtures = anchor / "src" / "moo_conformance" / "_db" / "startup"
    fixtures.mkdir(parents=True)
    outside = tmp_path / "outside.db"
    outside.write_text("outside", encoding="utf-8")
    linked = fixtures / "linked.db"
    try:
        linked.symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"symlinks unavailable: {exc}")
    runner = YamlTestRunner(
        Mock(),
        managed_server=Mock(),
        server_db_dir=str(fixtures),
        candidate_root=str(anchor),
    )
    suite = MooTestSuite(name="linked", server_db="linked.db", tests=[])

    with pytest.raises(ValueError, match="escapes"):
        runner._resolve_suite_server_db(suite, Mock())


def test_command_template_supports_manifest_and_server_dir(monkeypatch, tmp_path: Path):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")

    created = []

    def fake_popen(*args, **kwargs):
        created.append((args, kwargs))
        return _FakeProcess()

    monkeypatch.setattr("moo_conformance.server.subprocess.Popen", fake_popen)
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer(
        "fake-server --db {db} --port {port} --manifest {manifest} --dir {server_dir}",
        baseline,
    )
    server.start()

    command_args = created[0][0][0]
    assert "--manifest" in command_args
    manifest_arg = command_args[command_args.index("--manifest") + 1]
    assert manifest_arg.endswith("/profile.json")
    assert "--dir" in command_args
    server_dir_arg = command_args[command_args.index("--dir") + 1]
    assert server_dir_arg == server.manifest_path.parent.as_posix()


def test_managed_server_installs_exec_fixtures(monkeypatch, tmp_path: Path):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")

    monkeypatch.setattr(
        "moo_conformance.server.subprocess.Popen", lambda *args, **kwargs: _FakeProcess()
    )
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer("fake-server {db} {port}", baseline)
    try:
        server.start()

        assert server._temp_dir is not None
        fixture = Path(server._temp_dir) / "executables" / "test_io"
        assert fixture.read_text(encoding="utf-8").startswith("#!/bin/sh")
        windows_fixture = Path(server._temp_dir) / "executables" / "test_io.bat"
        assert windows_fixture.read_text(encoding="utf-8").startswith("@echo off")
        if os.name != "nt":
            assert fixture.stat().st_mode & stat.S_IXUSR
    finally:
        server.stop()


def test_restart_arguments_are_literal_and_apply_to_one_launch(monkeypatch, tmp_path):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")
    launches = []

    def launch(argv, **kwargs):
        launches.append((argv, kwargs))
        return _FakeProcess()

    monkeypatch.setattr("moo_conformance.server.subprocess.Popen", launch)
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30: None)
    server = ManagedServer("fake-server {db} {port}", baseline)
    arguments = ["--start-line", 'return "{db}; $(literal)";']
    try:
        server.start()
        original = launches[0][0]
        server.restart(arguments=arguments)
        assert launches[1][0] == [original[0], *arguments, *original[1:]]
        assert launches[1][1].get("shell", False) is False
        server.restart()
        assert launches[2][0] == original
        assert arguments == ["--start-line", 'return "{db}; $(literal)";']
    finally:
        server.stop()


def test_runner_forwards_restart_arguments():
    transport = Mock()
    transport.current_user = "wizard"
    server = Mock()
    server.process_log_offset = 0
    server.process_file_snapshot = {}
    runner = YamlTestRunner(transport, managed_server=server)
    arguments = ["--start-line", "return 1;"]
    runner._execute_restart_server(RestartServer(arguments=arguments), "startup")
    server.restart.assert_called_once_with(
        db_path=None, down_ms=0, ignore_sighup=False, arguments=arguments,
        checkpoint_timeout_ms=None, checkpoint_boundary=None,
    )
    transport.connect.assert_called_once_with("wizard")


def test_managed_server_opens_process_stdin_pipe(monkeypatch, tmp_path: Path):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")

    created = []

    def fake_popen(*args, **kwargs):
        created.append((args, kwargs))
        return _FakeProcess()

    monkeypatch.setattr("moo_conformance.server.subprocess.Popen", fake_popen)
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer("fake-server {db} {port}", baseline)
    server.start()

    assert created[0][1]["stdin"] == subprocess.PIPE


def test_managed_server_write_stdin(monkeypatch, tmp_path: Path):
    baseline = tmp_path / "baseline.db"
    baseline.write_text("baseline", encoding="utf-8")

    process = _FakeProcess()

    monkeypatch.setattr("moo_conformance.server.subprocess.Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(ManagedServer, "_find_free_port", lambda self: 17777)
    monkeypatch.setattr(ManagedServer, "_wait_for_port", lambda self, timeout=30.0: None)

    server = ManagedServer("fake-server {db} {port}", baseline)
    server.start()
    server.write_stdin("payload\n")

    assert process.stdin.getvalue() == b"payload\n"


class _FakeConfig:
    def __init__(self, env_name):
        self.env_name = env_name

    def getoption(self, name):
        if name == "--moo-login-script-env":
            return self.env_name
        raise AssertionError(name)


def test_load_login_script_from_env(monkeypatch):
    monkeypatch.setenv("MOO_LOGIN_SCRIPT_TEST", "connect {user}\n")

    assert _load_login_script(_FakeConfig("MOO_LOGIN_SCRIPT_TEST")) == [
        "connect {user}"
    ]


def test_load_login_script_env_requires_value(monkeypatch):
    monkeypatch.delenv("MOO_LOGIN_SCRIPT_TEST", raising=False)

    with pytest.raises(pytest.UsageError):
        _load_login_script(_FakeConfig("MOO_LOGIN_SCRIPT_TEST"))


def test_socket_transport_can_skip_standard_property_initialization():
    transport = SocketTransport(ensure_standard_properties=False)

    assert transport.ensure_standard_properties is False


def test_static_login_script_rejects_user_switch():
    transport = SocketTransport(login_script=["connect FixedUser"])
    transport.current_user = "wizard"

    with pytest.raises(RuntimeError, match="static login script"):
        transport.switch_user("programmer")


def test_login_script_substitutes_requested_user(monkeypatch):
    transport = SocketTransport(login_script=["connect {user}"])
    sent = []

    monkeypatch.setattr(transport, "_send", sent.append)
    monkeypatch.setattr(transport, "_consume_login_output", lambda: None)

    transport._login("Programmer")

    assert sent == ["connect Programmer"]


def test_snapshot_skips_file_removed_between_listing_and_stat(tmp_path, monkeypatch):
    # Toast renames its "<db>.new.#N#" checkpoint temporary when a dump
    # finishes; a snapshot racing that rename must not fail.
    (tmp_path / "Test.db").write_bytes(b"db")
    (tmp_path / "Test.db.new.#1#").write_bytes(b"partial")
    real_stat = os.stat

    def racing_stat(path, *args, **kwargs):
        if os.fspath(path).endswith("#1#"):
            os.remove(path)
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", racing_stat)
    assert set(snapshot_regular_files(tmp_path)) == {"Test.db"}


def test_snapshot_skips_directory_removed_after_listing(tmp_path, monkeypatch):
    (tmp_path / "Test.db").write_bytes(b"db")
    (tmp_path / "gone").mkdir()
    (tmp_path / "gone" / "file").write_bytes(b"x")
    real_scandir = os.scandir

    def racing_scandir(path):
        if os.fspath(path).endswith("gone"):
            raise FileNotFoundError(path)
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", racing_scandir)
    assert set(snapshot_regular_files(tmp_path)) == {"Test.db"}


def test_snapshot_of_missing_root_still_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        snapshot_regular_files(tmp_path / "missing")
