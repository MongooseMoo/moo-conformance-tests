"""Managed MOO server lifecycle for conformance testing.

Starts and stops a MOO server subprocess automatically when
--server-command is provided. When omitted, tests use an
externally managed server (the existing behavior).
"""

import errno
import os
import random
import re
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from importlib import resources
from pathlib import Path
from typing import TextIO

FileSnapshotSignature = tuple[int, int, int, int, int]

# Pause between connection attempts while a started server opens its port.
PORT_POLL_INTERVAL = 0.05

# Checkpoint lifecycle lines in the server log. Barn logs each dump_database()
# request, and "checkpoint started" / "checkpoint complete" (or "checkpoint
# failed") around each checkpoint. ToastStunt logs "CHECKPOINTING on <temp> ..."
# when a checkpoint starts and "CHECKPOINTING on <temp> finished" (then renames
# <temp>) or "Abandoning checkpoint attempt" when it ends; it logs a signal
# request, and logs the start of a dump_database() request in the main-loop pass
# that ran the requesting task.
CHECKPOINT_REQUEST_RE = re.compile(
    r"CHECKPOINTING: dump_database\(\) requested|CHECKPOINTING due to remote request signal"
)
CHECKPOINT_START_RE = re.compile(r'msg="checkpoint started"|CHECKPOINTING on (?P<temp>\S+) \.\.\.$')
CHECKPOINT_END_RE = re.compile(
    r'msg="checkpoint (?:complete|failed)"|CHECKPOINTING on (?P<temp>\S+) finished$'
    r"|Abandoning checkpoint attempt"
)
CHECKPOINT_SETTLE_POLL_S = 0.05
CHECKPOINT_SETTLE_TIMEOUT_MS = 30000


def checkpoint_log_pending(text: str, cwd: Path) -> str | None:
    """Describe the checkpoint the log shows unfinished, or None when settled."""
    started = ended = 0
    requested_after_start = False
    renamed_temp: Path | None = None
    for line in text.splitlines():
        line = line.rstrip()
        if CHECKPOINT_REQUEST_RE.search(line):
            requested_after_start = True
        elif CHECKPOINT_START_RE.search(line):
            started += 1
            requested_after_start = False
        elif match := CHECKPOINT_END_RE.search(line):
            ended += 1
            temp = match.group("temp")
            renamed_temp = cwd / temp if temp else None
    if started > ended:
        return f"{started - ended} checkpoint(s) started and not finished"
    if requested_after_start:
        return "a checkpoint request has not started"
    if renamed_temp is not None and renamed_temp.exists():
        return f"{renamed_temp.name} is not yet renamed"
    return None


# Where Linux publishes the port range it assigns to bind(0) and connect().
EPHEMERAL_PORT_RANGE_PATH = "/proc/sys/net/ipv4/ip_local_port_range"


def _ephemeral_port_range() -> tuple[int, int] | None:
    """Return the kernel's automatic port range, or None where it is not published."""
    try:
        low, high = Path(EPHEMERAL_PORT_RANGE_PATH).read_text().split()
        return int(low), int(high)
    except (OSError, ValueError):
        return None


def port_is_bindable(port: int) -> bool:
    """Whether a POSIX server could bind ``port`` now.

    The probe is a wildcard bind with SO_REUSEADDR, as a POSIX server binds:
    Linux refuses it while any address on the port is in use, and ignores
    TIME_WAIT connections.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("", port))
        except OSError:
            return False
        return True


def find_free_port(claims: ExitStack | None = None) -> int:
    """Pick a TCP port that a server launched later will bind.

    The harness cannot hold the TCP socket until the server binds it. A port
    from bind(0) lies in the kernel's ephemeral range, which the kernel hands
    to any socket on the machine that binds port 0 or connects, so another
    process could take it in that gap, or between a restart's old and new
    server (barn CI job 136750729168: the restarted Barn failed to bind
    43897 while another process's listener accepted on it). Where Linux
    publishes that range, pick a port outside it, which only an explicit bind
    of that number can take.
    """
    span = _ephemeral_port_range()
    if span is None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("", 0))
            return s.getsockname()[1]
    low, high = span
    candidates = [*range(1024, low), *range(high + 1, 65536)]
    for port in random.sample(candidates, len(candidates)):
        # Linux runners share a network namespace even with separate /tmp
        # directories. Hold the name across restarts without blocking the
        # engine's TCP bind. One-off probes must respect existing claims too.
        with ExitStack() as probe:
            if sys.platform == "linux":
                claim = probe.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM))
                try:
                    claim.bind(f"\0moo-conformance-port-{port}")
                except OSError as exc:
                    if exc.errno == errno.EADDRINUSE:
                        continue
                    raise
            if not port_is_bindable(port):
                continue
            if claims is not None:
                claims.enter_context(probe.pop_all())
            return port
    raise RuntimeError(f"No bindable TCP port outside the ephemeral range {low}-{high}")


# The real Popen class, kept before anything can replace subprocess.Popen: only
# a real child process has a PID that taskkill can end.
_REAL_POPEN = subprocess.Popen

_TCP_STATES = {
    "01": "ESTABLISHED",
    "02": "SYN_SENT",
    "03": "SYN_RECV",
    "04": "FIN_WAIT1",
    "05": "FIN_WAIT2",
    "07": "CLOSE",
    "08": "CLOSE_WAIT",
    "09": "LAST_ACK",
    "0A": "LISTEN",
    "0B": "CLOSING",
}


def describe_port_sockets(port: int) -> str:
    """Name the sockets on local TCP ``port`` and the processes that own them.

    Read from Linux /proc; "" where it is unavailable or nothing is on the
    port. TIME_WAIT is left out: servers bind with SO_REUSEADDR, so it cannot
    block them. A process another user owns is reported by uid only.
    """
    rows: list[tuple[str, str, str]] = []
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(table).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            state = _TCP_STATES.get(fields[3])
            if state is not None and int(fields[1].rsplit(":", 1)[1], 16) == port:
                rows.append((fields[9], state, fields[7]))
    if not rows:
        return ""
    inodes = {inode for inode, _, _ in rows}
    owners: dict[str, str] = {}
    for pid_dir in Path("/proc").iterdir():
        if not pid_dir.name.isdigit():
            continue
        try:
            fds = os.listdir(pid_dir / "fd")
        except OSError:
            continue
        for fd in fds:
            try:
                target = os.readlink(pid_dir / "fd" / fd)
            except OSError:
                continue
            inode = target.removeprefix("socket:[").removesuffix("]")
            if inode in inodes and inode not in owners:
                try:
                    command = (pid_dir / "cmdline").read_bytes()
                except OSError:
                    command = b""
                owners[inode] = (
                    f"pid {pid_dir.name}: "
                    + command.replace(b"\0", b" ").decode(errors="replace").strip()
                )
    return "\n".join(
        f"{state} uid {uid} {owners.get(inode, 'owner not readable')}" for inode, state, uid in rows
    )


def file_snapshot_signature(info: os.stat_result) -> FileSnapshotSignature:
    """Return identity and mutation fields used by launch/test freshness gates."""
    return (
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def snapshot_regular_files(root: str | os.PathLike[str]) -> dict[str, FileSnapshotSignature]:
    """Snapshot regular files under ``root`` without traversing links/reparse points."""
    snapshot: dict[str, FileSnapshotSignature] = {}
    root_path = os.fspath(root)
    stack = [(root_path, "")]
    while stack:
        directory, relative_directory = stack.pop()
        try:
            entries = list(os.scandir(directory))
        except FileNotFoundError:
            # A subdirectory removed after its parent was listed no longer
            # exists; the root itself must exist.
            if relative_directory == "":
                raise
            continue
        for entry in entries:
            # DirEntry.stat() can report zero identity fields for regular
            # files on Windows; os.stat() preserves the handle-comparable ID.
            try:
                info = os.stat(entry.path, follow_symlinks=False)
            except FileNotFoundError:
                # The server can remove a file between listing and stat, e.g.
                # Toast renaming its "<db>.new.#N#" checkpoint temporary when a
                # dump completes. It is absent from the resulting snapshot.
                continue
            attributes = getattr(info, "st_file_attributes", 0)
            is_reparse = bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
            if stat.S_ISLNK(info.st_mode) or is_reparse:
                continue
            relative = os.path.join(relative_directory, entry.name)
            if stat.S_ISDIR(info.st_mode):
                stack.append((entry.path, relative))
            elif stat.S_ISREG(info.st_mode):
                snapshot[relative.replace(os.sep, "/")] = file_snapshot_signature(info)
    return snapshot


def normalize_process_termination(
    returncode: int,
    platform_name: str | None = None,
    *,
    abort_signal_number: int | None = None,
) -> str | None:
    """Normalize narrowly proven process statuses to a portable termination.

    ``abort`` accepts only a direct POSIX SIGABRT return code or the Windows CRT
    abort status 3.  A positive wrapper/ordinary exit status is ambiguous and
    therefore remains unrecognized, as does every other code or signal.
    """
    platform_name = os.name if platform_name is None else platform_name
    if platform_name == "nt":
        return "abort" if returncode == 3 else None
    abort_signal_number = (
        int(signal.SIGABRT) if abort_signal_number is None else abort_signal_number
    )
    if platform_name == "posix" and returncode == -abort_signal_number:
        return "abort"
    return None


class ManagedServerLifecycleError(RuntimeError):
    """Terminal managed-server failure with stable first-failure evidence."""

    def __init__(
        self,
        message: str,
        *,
        returncode: int | None = None,
        log_path: str | None = None,
        log_tail: str = "",
    ) -> None:
        details = [message]
        if returncode is not None:
            details.append(f"First process return code: {returncode}")
        if log_path is not None:
            details.append(f"Server log: {log_path}")
        if log_tail:
            details.append(f"--- server log tail ---\n{log_tail}\n--- end server log tail ---")
        super().__init__("\n".join(details))
        self.returncode = returncode
        self.log_path = log_path
        self.log_tail = log_tail


class RestartCommandError(RuntimeError):
    """The --restart-server-command server did not start on the kept database.

    This fails the test that restarted. The next launch from a fresh database
    uses --server-command, so the session continues.
    """


class ManagedServer:
    """Manages a MOO server subprocess for the duration of a test session."""

    def __init__(
        self,
        command_template: str,
        db_path: Path,
        port: int | None = None,
        host: str = "localhost",
        restart_command_template: str | None = None,
        fixture_port_count: int = 0,
    ):
        self.command_template = command_template
        # When set, a launch that keeps the working database uses this command
        # instead, so another engine boots from the database this one wrote.
        self.restart_command_template = restart_command_template
        self._on_restart_command = False
        self._default_db_path = db_path
        self.db_path = db_path
        self.host = host
        self._requested_port = port
        self._port: int | None = None
        self._port_claims = ExitStack()
        self._fixture_port_count = fixture_port_count
        self._fixture_ports: list[int] = []
        self._fixture_sockets: dict[int, socket.socket] = {}
        self._process: subprocess.Popen | None = None
        self._temp_dir: str | None = None
        self._log_path: str | None = None
        self._log_file: TextIO | None = None
        self._db_copy_path: Path | None = None
        self._manifest_path: Path | None = None
        self._process_log_offset: int | None = None
        self._process_file_snapshot: dict[str, FileSnapshotSignature] | None = None
        self._lifecycle_failure: ManagedServerLifecycleError | None = None

    @property
    def port(self) -> int:
        if self._port is None:
            raise RuntimeError("Server not started")
        return self._port

    def _reserve_fixture_ports(self) -> None:
        sockets: dict[int, socket.socket] = {}
        with ExitStack() as cleanup:
            for _ in range(self._fixture_port_count):
                port = find_free_port(self._port_claims)
                while port == self._port:
                    port = find_free_port(self._port_claims)
                reservation = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                cleanup.callback(reservation.close)
                if sys.platform == "win32":
                    reservation.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                reservation.bind(("", port))
                sockets[port] = reservation
            cleanup.pop_all()
        self._fixture_ports = list(sockets)
        self._fixture_sockets = sockets

    def take_fixture_port(self) -> int:
        """Release one pre-start reservation for the test-owned listener."""
        if not self._fixture_sockets:
            raise RuntimeError("No reserved managed fixture port remains")
        port = next(iter(self._fixture_sockets))
        self._fixture_sockets.pop(port).close()
        return port

    @property
    def log_path(self) -> str | None:
        return self._log_path

    @property
    def default_db_path(self) -> Path:
        return self._default_db_path

    @property
    def on_restart_command(self) -> bool:
        """Whether the latest launch used the restart command."""
        return self._on_restart_command

    @property
    def manifest_path(self) -> Path:
        if self._manifest_path is None:
            raise RuntimeError("Server not started")
        return self._manifest_path

    @property
    def process_log_offset(self) -> int:
        """Append-only log boundary recorded immediately before this launch."""
        if self._process_log_offset is None:
            raise RuntimeError("Server not started")
        return self._process_log_offset

    @property
    def process_file_snapshot(self) -> dict[str, FileSnapshotSignature]:
        """Regular-file state captured immediately before this process launch."""
        if self._process_file_snapshot is None:
            raise RuntimeError("Server not started")
        return dict(self._process_file_snapshot)

    def start(
        self,
        db_path: Path | None = None,
        wait_for_port: bool = True,
        ignore_sighup: bool = False,
        arguments: list[str] | None = None,
    ) -> None:
        """Start the server subprocess.

        When wait_for_port is False, the process is started and may exit on its
        own after startup repair / dump processing without ever accepting a
        socket connection.
        """
        if self._lifecycle_failure is not None:
            raise self._lifecycle_failure

        selected_db_path = db_path if db_path is not None else self.db_path
        previous_db_copy_path = self._db_copy_path
        pending_copy_path: Path | None = None
        rollback_copy_path: Path | None = None
        db_copy_path: Path | None = None
        use_restart_command = False

        def restore_failed_copy() -> None:
            if pending_copy_path is not None:
                pending_copy_path.unlink(missing_ok=True)
            if rollback_copy_path is not None and rollback_copy_path.exists():
                if db_copy_path is None:
                    raise RuntimeError("Managed server rollback target is missing")
                os.replace(rollback_copy_path, db_copy_path)
            elif (
                db_copy_path is not None
                and db_copy_path != previous_db_copy_path
                and db_copy_path.exists()
            ):
                db_copy_path.unlink()

        try:
            # Pick a port once (or use explicitly requested port).
            if self._port is None:
                if self._requested_port is not None:
                    self._port = self._requested_port
                else:
                    self._port = self._find_free_port()
            if self._fixture_port_count and not self._fixture_ports:
                self._reserve_fixture_ports()

            # Create temp directory and copy the selected database into it.
            created_temp_dir = self._temp_dir is None
            if created_temp_dir:
                self._temp_dir = tempfile.mkdtemp(prefix="moo_conformance_")
            if self._temp_dir is None:
                raise RuntimeError("Managed server temp directory is missing")

            if previous_db_copy_path is None or db_path is not None:
                db_copy_path = Path(self._temp_dir, selected_db_path.name)
            else:
                db_copy_path = previous_db_copy_path

            manifest_path = Path(self._temp_dir, "profile.json")
            # ToastStunt resolves file I/O paths under FILE_SUBDIR, which is "files".
            Path(self._temp_dir, "files").mkdir(exist_ok=True)
            self._install_exec_fixtures()

            # On the initial start, or when explicitly switching suites to a
            # different source database, refresh the managed working copy from the
            # selected input DB. Stage the copy first so a missing source cannot
            # overwrite the last successfully selected working database.
            fresh_copy = created_temp_dir or db_path is not None or not db_copy_path.exists()
            use_restart_command = self.restart_command_template is not None and not fresh_copy
            if fresh_copy:
                pending_copy_path = db_copy_path.with_name(db_copy_path.name + ".pending")
                pending_copy_path.unlink(missing_ok=True)
                shutil.copy2(selected_db_path, pending_copy_path)
                if db_copy_path == previous_db_copy_path and db_copy_path.exists():
                    rollback_copy_path = db_copy_path.with_name(db_copy_path.name + ".rollback")
                    rollback_copy_path.unlink(missing_ok=True)
                    os.replace(db_copy_path, rollback_copy_path)
                os.replace(pending_copy_path, db_copy_path)
                pending_copy_path = None
            db_dest = db_copy_path

            for checkpoint_output in self._checkpoint_output_candidates(db_dest):
                checkpoint_output.unlink(missing_ok=True)

            # Use forward slashes so shlex.split doesn't eat backslashes
            db_posix = db_dest.as_posix()

            # Substitute placeholders in command template
            command_template = (
                self.restart_command_template if use_restart_command else self.command_template
            )
            assert command_template is not None
            command = command_template.format(
                port=self._port,
                fixture_ports=",".join(map(str, self._fixture_ports)),
                db=db_posix,
                manifest=manifest_path.as_posix(),
                server_dir=Path(self._temp_dir).as_posix(),
                log=Path(self._temp_dir, "server.log").as_posix(),
            )

            # Open log file for server output
            self._log_path = os.path.join(self._temp_dir, "server.log")
            self._log_file = open(self._log_path, "a")
            self._log_file.flush()
            self._process_log_offset = os.path.getsize(self._log_path)
            self._process_file_snapshot = snapshot_regular_files(self._temp_dir)

            argv = shlex.split(command)
            argv[1:1] = arguments or []
            if ignore_sighup:
                if os.name != "posix":
                    raise ValueError("ignore_sighup requires POSIX")
                # exec preserves the managed PID and the inherited SIG_IGN.
                # Avoid preexec_fn, which is unsafe in a threaded harness.
                argv = [
                    sys.executable,
                    "-c",
                    (
                        "import os,signal,sys; "
                        "signal.signal(signal.SIGHUP, signal.SIG_IGN); "
                        "os.execvp(sys.argv[1], sys.argv[1:])"
                    ),
                    *argv,
                ]

            # Start server process
            self._on_restart_command = use_restart_command
            self._process = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=self._log_file,
                stderr=subprocess.STDOUT,
                cwd=self._temp_dir,
            )

            # Some canned DB fixtures are intended to start, repair, dump, and exit
            # without staying up long enough for a socket handshake. Their exit is
            # only a failure if a later operation requires a live transport.
            if wait_for_port:
                self._wait_for_port(timeout=30.0)

            if rollback_copy_path is not None:
                rollback_copy_path.unlink(missing_ok=True)
            if (
                previous_db_copy_path is not None
                and previous_db_copy_path != db_copy_path
                and previous_db_copy_path.exists()
            ):
                previous_db_copy_path.unlink()
            self.db_path = selected_db_path
            self._db_copy_path = db_copy_path
            self._manifest_path = manifest_path
        except ManagedServerLifecycleError as restart_failure:
            self.stop(preserve_temp=True)
            restore_failed_copy()
            if use_restart_command:
                # The other engine rejecting this database is the restarting
                # test's result, not the end of the session.
                self._lifecycle_failure = None
                raise RestartCommandError(str(restart_failure)) from restart_failure
            raise
        except Exception as exc:
            failure = self._record_lifecycle_failure(
                f"Managed server start failed for database {selected_db_path}: "
                f"{type(exc).__name__}: {exc}"
            )
            self.stop(preserve_temp=True)
            restore_failed_copy()
            raise failure from exc

    def stop(self, preserve_temp: bool = False) -> None:
        """Stop the server and optionally clean up temp directory."""
        if self._process is not None:
            try:
                if os.name == "nt" and isinstance(self._process, _REAL_POPEN):
                    # TerminateProcess ends only the launched PID; a .bat
                    # launcher's java child would outlive it.
                    subprocess.run(
                        ["taskkill", "/PID", str(self._process.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                    )
                else:
                    self._process.terminate()
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=5)
            except OSError:
                try:
                    self._process.wait(timeout=5)
                except Exception:
                    pass
            self._process = None

        if self._log_file is not None:
            self._log_file.close()
            self._log_file = None

        if not preserve_temp:
            for reservation in self._fixture_sockets.values():
                reservation.close()
            self._fixture_sockets.clear()
            self._fixture_ports.clear()
            self._port_claims.close()
            self._port = None

        if not preserve_temp and self._temp_dir is not None:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
            self._temp_dir = None
            self._db_copy_path = None
            self._manifest_path = None
            self._process_log_offset = None
            self._process_file_snapshot = None

    def write_stdin(self, text: str) -> None:
        """Write text to the managed server process stdin."""
        if self._lifecycle_failure is not None:
            raise self._lifecycle_failure
        if self._process is None:
            raise self._record_lifecycle_failure(
                "Managed server is not running while stdin is required"
            )
        if self._process.stdin is None:
            raise self._record_lifecycle_failure("Managed server stdin is not writable")
        returncode = self._process.poll()
        if returncode is not None:
            raise self._record_lifecycle_failure(
                "Managed server exited unexpectedly while stdin is required",
                returncode=returncode,
            )

        try:
            self._process.stdin.write(text.encode("utf-8"))
            self._process.stdin.flush()
        except OSError as exc:
            failure = self._record_lifecycle_failure(
                f"Managed server stdin write failed: {type(exc).__name__}: {exc}"
            )
            raise failure from exc

    def send_signal(self, name: str) -> None:
        """Deliver a named POSIX signal to the directly managed PID only."""
        if os.name != "posix":
            raise ValueError("signal_server requires POSIX")
        if name not in {item.name for item in signal.Signals}:
            raise ValueError(f"Unknown signal_server signal: {name!r}")
        self.require_transport()
        assert self._process is not None
        try:
            self._process.send_signal(signal.Signals[name])
        except OSError as exc:
            raise self._record_lifecycle_failure(
                f"Managed server signal {name} delivery failed: {exc}"
            ) from exc

    def require_transport(self) -> None:
        """Fail with stable evidence if a live managed transport is unavailable."""
        if self._lifecycle_failure is not None:
            raise self._lifecycle_failure
        if self._process is None:
            raise self._record_lifecycle_failure(
                "Managed server is not running while a live transport is required"
            )
        returncode = self._process.poll()
        if returncode is not None:
            raise self._record_lifecycle_failure(
                "Managed server exited unexpectedly while a live transport is required",
                returncode=returncode,
            )

    def restart_command_exit(self, timeout: float = 2.0) -> RestartCommandError | None:
        """Describe a restart-command server that exited after opening its port.

        Returns None when the latest launch used --server-command or its
        process is still running after ``timeout`` seconds.
        """
        if not self._on_restart_command or self._process is None:
            return None
        try:
            returncode = self._process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None
        return RestartCommandError(
            str(
                ManagedServerLifecycleError(
                    self._with_port_sockets("Managed server exited after opening its port"),
                    returncode=returncode,
                    log_path=self._log_path,
                    log_tail=self._read_log_tail(),
                )
            )
        )

    def wait_for_exit(self, timeout_ms: int) -> int:
        """Wait for natural process exit without terminating or killing it."""
        if self._process is None:
            raise RuntimeError("Server process is not started")
        try:
            return self._process.wait(timeout=timeout_ms / 1000.0)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"Server did not exit naturally within {timeout_ms} ms") from exc

    def restart(
        self,
        db_path: Path | None = None,
        wait_for_port: bool = True,
        down_ms: int = 0,
        checkpoint_timeout_ms: int | None = None,
        checkpoint_boundary: dict[str, FileSnapshotSignature] | None = None,
        ignore_sighup: bool = False,
        arguments: list[str] | None = None,
    ) -> None:
        """Restart the server process in-place, preserving the working database.

        down_ms keeps the process fully stopped for that long before starting
        it back up, simulating genuine offline downtime (e.g. between a
        checkpoint and the next boot) -- unlike a post-restart wait, which
        only delays after the new process is already up and reconnected.
        """
        if self._lifecycle_failure is not None:
            raise self._lifecycle_failure
        if checkpoint_timeout_ms is not None and (
            db_path is not None or checkpoint_boundary is None
        ):
            raise ValueError("Checkpoint restart requires a boundary and the current database")
        if db_path is None:
            # Capture the requested checkpoint before stopping the server.
            # Toast performs a separate graceful-shutdown dump on SIGTERM,
            # which can overwrite {db}.out and must not become the artifact
            # adopted by an explicit restart checkpoint test.
            self._sync_checkpoint_output(checkpoint_timeout_ms, checkpoint_boundary)
        self.stop(preserve_temp=True)
        # The restarted server reuses the same port. A process the old server
        # forked (ToastStunt's checkpointer child) inherits its listening
        # socket and can outlive it; launching before that socket closes
        # makes the new server fail to bind.
        self._wait_for_port_release(timeout=30.0)
        if down_ms > 0:
            time.sleep(down_ms / 1000.0)
        if arguments is not None:
            self.start(
                db_path=db_path,
                wait_for_port=wait_for_port,
                ignore_sighup=ignore_sighup,
                arguments=arguments,
            )
        elif db_path is None:
            if ignore_sighup:
                self.start(wait_for_port=wait_for_port, ignore_sighup=True)
            else:
                self.start(wait_for_port=wait_for_port)
        else:
            if ignore_sighup:
                self.start(db_path=db_path, wait_for_port=wait_for_port, ignore_sighup=True)
            else:
                self.start(db_path=db_path, wait_for_port=wait_for_port)

    def _sync_checkpoint_output(
        self,
        timeout_ms: int | None = None,
        boundary: dict[str, FileSnapshotSignature] | None = None,
    ) -> None:
        """Adopt common external checkpoint outputs back into the input DB path.

        Some servers (e.g., ToastStunt) write checkpoints to a separate output
        file (often `{db}.out` or `{db}.new`) rather than replacing the input DB in-place.
        For restart-based persistence tests, promote the newest known output
        file to the managed input DB path if present.
        """
        if self._db_copy_path is None:
            if timeout_ms is not None:
                raise RuntimeError("No managed database to checkpoint")
            return

        deadline = time.monotonic() + (timeout_ms or 0) / 1000
        while True:
            best: Path | None = None
            best_mtime = -1
            for cand in self._checkpoint_output_candidates():
                try:
                    info = cand.lstat()
                except FileNotFoundError:
                    continue
                if not stat.S_ISREG(info.st_mode):
                    continue
                if timeout_ms is not None:
                    assert boundary is not None
                    key = cand.relative_to(self._db_copy_path.parent).as_posix()
                    previous = boundary.get(key)
                    if previous is not None and previous[:4] == file_snapshot_signature(info)[:4]:
                        continue
                if info.st_mtime_ns > best_mtime:
                    best = cand
                    best_mtime = info.st_mtime_ns

            if best is not None:
                shutil.copy2(best, self._db_copy_path)
                return
            if timeout_ms is None:
                return
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"No fresh completed checkpoint within {timeout_ms} ms; "
                    "managed server was not stopped"
                )
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))

    def settle_checkpoint_output(self, timeout_ms: int = CHECKPOINT_SETTLE_TIMEOUT_MS) -> None:
        """Wait until every checkpoint this process has logged is published.

        A test's checkpoint freshness boundary must not count a checkpoint an
        earlier test requested: that file holds the earlier state, and a
        restart adopting it loses this test's writes. The caller first
        completes a command round trip, so every earlier request has written
        its log line. Output is settled when every logged checkpoint start has
        its completion, no request follows the last start, and ToastStunt has
        renamed its finished temporary file.
        """
        if self._log_path is None or self._process_log_offset is None:
            return
        deadline = time.monotonic() + timeout_ms / 1000
        while True:
            with open(self._log_path, encoding="utf-8", errors="replace") as log:
                log.seek(self._process_log_offset)
                pending = checkpoint_log_pending(log.read(), Path(self._temp_dir or "."))
            if pending is None:
                return
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Checkpoint requested before this test did not finish within "
                    f"{timeout_ms} ms: {pending}"
                )
            time.sleep(CHECKPOINT_SETTLE_POLL_S)

    def _checkpoint_output_candidates(self, db_copy_path: Path | None = None) -> list[Path]:
        src = db_copy_path if db_copy_path is not None else self._db_copy_path
        if src is None:
            return []
        return [
            Path(str(src) + ".out"),
            Path(str(src) + ".new"),
            src.with_suffix(src.suffix + ".new"),
            src.with_suffix(".out.db"),
            src.with_suffix(".new.db"),
        ]

    def _find_free_port(self) -> int:
        """Find an available TCP port."""
        return find_free_port(self._port_claims)

    def _install_exec_fixtures(self) -> None:
        """Install packaged exec() fixtures into the managed server directory."""
        if self._temp_dir is None:
            raise RuntimeError("Managed server temp directory is missing")

        fixture_root = resources.files("moo_conformance") / "_exec_fixtures"
        if not fixture_root.is_dir():
            return

        exec_dir = Path(self._temp_dir, "executables")
        exec_dir.mkdir(exist_ok=True)

        for fixture in fixture_root.iterdir():
            if not fixture.is_file():
                continue
            target = exec_dir / fixture.name
            with fixture.open("rb") as source, target.open("wb") as dest:
                shutil.copyfileobj(source, dest)
            target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def _wait_for_port(self, timeout: float = 30.0) -> None:
        """Poll until the server port accepts connections."""
        assert self._port is not None
        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:
            # Check if process died
            if self._process is not None and self._process.poll() is not None:
                raise self._record_lifecycle_failure(
                    self._with_port_sockets("Managed server exited before accepting connections"),
                    returncode=self._process.returncode,
                )

            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(1.0)
                    s.connect((self.host, self._port))
                    return  # Connection succeeded
            except (ConnectionRefusedError, OSError):
                time.sleep(PORT_POLL_INTERVAL)

        raise self._record_lifecycle_failure(
            f"Managed server did not accept connections on port {self._port} within {timeout}s"
        )

    def _wait_for_port_release(self, timeout: float = 30.0) -> None:
        """Poll until no socket is listening on the server port.

        Only POSIX servers fork children that inherit the listener. Windows
        bind rules differ (SO_REUSEADDR there can take over a live port), so
        the probe (port_is_bindable) is not used on Windows.
        """
        if self._port is None or os.name != "posix":
            return
        deadline = time.monotonic() + timeout

        while True:
            if port_is_bindable(self._port):
                return
            if time.monotonic() >= deadline:
                raise self._record_lifecycle_failure(
                    f"Managed server port {self._port} was still bound {timeout}s "
                    "after the previous server exited (a process it forked may "
                    "still hold the listening socket)"
                )
            time.sleep(PORT_POLL_INTERVAL)

    def _with_port_sockets(self, message: str) -> str:
        """Append what holds the server port, so a failed bind names its holder."""
        held = describe_port_sockets(self._port) if self._port is not None else ""
        if not held:
            return message
        return f"{message}\nSockets on port {self._port} after the server exited:\n{held}"

    def _record_lifecycle_failure(
        self,
        message: str,
        *,
        returncode: int | None = None,
    ) -> ManagedServerLifecycleError:
        """Latch and return the first root lifecycle failure."""
        if self._lifecycle_failure is None:
            if returncode is None and self._process is not None:
                returncode = self._process.poll()
            self._lifecycle_failure = ManagedServerLifecycleError(
                message,
                returncode=returncode,
                log_path=self._log_path,
                log_tail=self._read_log_tail(),
            )
        return self._lifecycle_failure

    def _read_log_tail(self, limit: int = 8192) -> str:
        if self._log_file is not None:
            try:
                self._log_file.flush()
            except OSError:
                pass
        if self._log_path is None or not os.path.exists(self._log_path):
            return ""
        try:
            with open(self._log_path, "rb") as log:
                log.seek(0, os.SEEK_END)
                size = min(max(limit, 0), log.tell())
                log.seek(-size, os.SEEK_END)
                return log.read(size).decode("utf-8", errors="replace")
        except OSError as exc:
            return f"(could not read server log: {exc})"
