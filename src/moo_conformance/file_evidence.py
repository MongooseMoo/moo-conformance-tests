"""Safe reads of files a server wrote.

A test names a file by its path under a root directory. The file is opened
once, without following links, and every check uses that one descriptor.
"""

from __future__ import annotations

import os
import re
import stat

from .database_dump import DumpedAnonymous, DumpedWaif, parse_suspended_task_state
from .expectations import ConformanceAssertionError
from .path_confinement import is_link_or_reparse_point
from .schema import FileAssertion, SuspendedTaskAssertion
from .server import FileSnapshotSignature, file_snapshot_signature


def open_confined_file(root: str, relative_path: str, context: str) -> tuple[int, str]:
    """Open a regular file under ``root`` and prove the descriptor is that path.

    Returns:
        The descriptor, which the caller closes, and the normalized relative path
    """
    parts = _relative_parts(relative_path, context)
    base = os.path.realpath(root)
    _check_components(base, parts, context)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(os.path.join(base, *parts), flags)
    try:
        path_info = _check_components(base, parts, context)
        if not os.path.samestat(path_info, os.fstat(descriptor)):
            raise ConformanceAssertionError(f"{context}: path identity changed during open")
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor, "/".join(parts)


def read_stable_file(
    descriptor: int, display_path: str, context: str
) -> tuple[bytes, FileSnapshotSignature]:
    """Read a whole file through its descriptor and reject a write during the read."""
    before = file_snapshot_signature(os.fstat(descriptor))
    os.lseek(descriptor, 0, os.SEEK_SET)
    chunks: list[bytes] = []
    while chunk := os.read(descriptor, 64 * 1024):
        chunks.append(chunk)
    data = b"".join(chunks)
    after = os.fstat(descriptor)
    signature = file_snapshot_signature(after)
    # Identity, size, and mtime show a write. ctime also moves when a server
    # adds or drops a hard link to the finished file, which leaves the bytes alone.
    if before[:4] != signature[:4] or len(data) != after.st_size:
        raise ConformanceAssertionError(f"{context}: {display_path!r} changed while being read")
    return data, signature


def _relative_parts(relative_path: str, context: str) -> list[str]:
    """Reject absolute, empty, dot, and parent-traversal path syntax."""
    parts = relative_path.replace("\\", "/").split("/")
    if (
        os.path.isabs(relative_path)
        or re.match(r"[A-Za-z]:", relative_path) is not None
        or any(part in {"", ".", ".."} for part in parts)
    ):
        raise ConformanceAssertionError(f"{context}: unsafe relative path {relative_path!r}")
    return parts


def _check_components(base: str, parts: list[str], context: str) -> os.stat_result:
    """Require directories, without links, down to a regular file."""
    *directories, name = parts
    current = base
    for directory in directories:
        current = os.path.join(current, directory)
        if not stat.S_ISDIR(_stat_unlinked(current, directory, context).st_mode):
            raise ConformanceAssertionError(
                f"{context}: path component {directory!r} is not a directory"
            )
    info = _stat_unlinked(os.path.join(current, name), name, context)
    if not stat.S_ISREG(info.st_mode):
        raise ConformanceAssertionError(f"{context}: target is not a regular file")
    return info


def _stat_unlinked(path: str, part: str, context: str) -> os.stat_result:
    info = os.lstat(path)
    if is_link_or_reparse_point(info):
        raise ConformanceAssertionError(
            f"{context}: path component {part!r} is a symlink or reparse point"
        )
    return info


def verify_file_content(
    data: bytes, assertion: FileAssertion, reference_dir: str | None, context: str
) -> None:
    """Enforce every content assertion on a file's bytes.

    Args:
        reference_dir: Directory holding the file that ``equals_file`` names
    """
    content = data.decode("utf-8", errors="replace")
    if assertion.contains is not None and assertion.contains not in content:
        raise ConformanceAssertionError(
            f"{context}: expected file {assertion.path!r} to contain "
            f"{assertion.contains!r}, but it was not found.\nFile content:\n{excerpt(content)}"
        )
    if assertion.suspended_task is not None:
        _verify_suspended_task(content, assertion.suspended_task, assertion.path, context)
    if assertion.equals_file is not None:
        if reference_dir is None:
            raise ConformanceAssertionError(
                f"{context} uses equals_file but no server DB "
                "directory is configured (use --server-db-dir)"
            )
        expected = _read_reference_file(reference_dir, assertion.equals_file, context)
        _verify_same_bytes(data, expected, assertion.path, assertion.equals_file, context)


def excerpt(content: str, limit: int = 500) -> str:
    """The start of some text, for an error message."""
    if len(content) <= limit:
        return content
    return f"{content[:limit]}... ({len(content)} characters total)"


def _read_reference_file(root: str, relative_path: str, context: str) -> bytes:
    try:
        descriptor, _ = open_confined_file(root, relative_path, f"{context} equals_file")
        try:
            return read_stable_file(descriptor, relative_path, context)[0]
        finally:
            os.close(descriptor)
    except OSError as exc:
        raise ConformanceAssertionError(f"{context}: could not compare bytes: {exc}") from exc


def _verify_same_bytes(
    actual: bytes, expected: bytes, path: str, reference_path: str, context: str
) -> None:
    if actual == expected:
        return
    mismatch = next(
        (index for index, pair in enumerate(zip(actual, expected)) if pair[0] != pair[1]),
        min(len(actual), len(expected)),
    )
    raise ConformanceAssertionError(
        f"{context}: {path!r} does not byte-match {reference_path!r}; "
        f"first mismatch offset {mismatch}, "
        f"actual length {len(actual)}, expected length {len(expected)}"
    )


def _verify_suspended_task(
    content: str, expected: SuspendedTaskAssertion, path: str, context: str
) -> None:
    """Verify the WAIF and anonymous object held by the one suspended activation."""
    try:
        state, owners = parse_suspended_task_state(content)
    except ValueError as exc:
        raise ConformanceAssertionError(
            f"{context}: {path!r} has invalid suspended-task structure: {exc}"
        ) from exc
    if not isinstance(state, list):
        raise ConformanceAssertionError(f"{context}: suspended state is not a list")
    if len(state) != 2:
        raise ConformanceAssertionError(
            f"{context}: suspended state must contain exactly two roots"
        )
    waif, anonymous = state
    actual = (
        waif.class_object if isinstance(waif, DumpedWaif) else None,
        waif.owner if isinstance(waif, DumpedWaif) else None,
        anonymous.object if isinstance(anonymous, DumpedAnonymous) else None,
    )
    wanted = (expected.waif_class, expected.waif_owner, expected.anonymous_object)
    if actual != wanted:
        raise ConformanceAssertionError(
            f"{context}: suspended state roots {actual!r} do not match {wanted!r}"
        )
    actual_owner = owners.get(expected.anonymous_object)
    if actual_owner != expected.anonymous_owner:
        raise ConformanceAssertionError(
            f"{context}: anonymous #{expected.anonymous_object} "
            f"owner {actual_owner!r} does not match {expected.anonymous_owner}"
        )
