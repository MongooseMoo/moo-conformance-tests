"""Changes a test makes to files in the managed server's directory.

Every path is relative to that directory and must stay inside it.
"""

from __future__ import annotations

import os
from pathlib import Path

from .expectations import ConformanceAssertionError
from .path_confinement import require_confined_path


def write_file(server_dir: str, relative_path: str, content: str, context: str) -> None:
    """Write a text file, creating its parent directories."""
    base = os.path.realpath(server_dir)
    target = os.path.realpath(os.path.join(base, relative_path))
    if not target.startswith(base + os.sep) and target != base:
        raise ConformanceAssertionError(
            f"{context}: path {relative_path!r} resolves to "
            f"{target!r} which is outside server directory {base!r}"
        )
    os.makedirs(os.path.dirname(target), exist_ok=True)
    try:
        with open(target, "w", encoding="utf-8") as file:
            file.write(content)
    except OSError as exc:
        raise ConformanceAssertionError(
            f"{context}: could not write file {relative_path!r}: {exc}"
        ) from exc


def rename_file(server_dir: str, source: str, destination: str) -> None:
    """Rename a regular file without replacing an existing one."""
    base = Path(server_dir).resolve()
    old, new = (_renamable_path(base, name) for name in (source, destination))
    if new.exists():
        raise ConformanceAssertionError(f"rename_file destination exists: {destination!r}")
    if not old.is_file():
        raise ConformanceAssertionError(f"rename_file source is not a regular file: {source!r}")
    try:
        old.rename(new)
    except OSError as exc:
        raise ConformanceAssertionError(f"rename_file failed: {exc}") from exc


def change_mode(server_dir: str, relative_path: str, mode: int) -> None:
    """Change the permissions of an existing file or directory."""
    if os.name != "posix":
        raise ConformanceAssertionError("chmod requires a POSIX host")
    target = require_confined_path(server_dir, Path(server_dir) / relative_path, label="chmod path")
    if not target.is_file() and not target.is_dir():
        raise ConformanceAssertionError("chmod requires a regular file or directory")
    try:
        target.chmod(mode)
    except OSError as exc:
        raise ConformanceAssertionError(f"chmod failed for {relative_path!r}: {exc}") from exc


def _renamable_path(base: Path, name: str) -> Path:
    path = base / name
    if not path.resolve().is_relative_to(base):
        raise ConformanceAssertionError(f"rename_file path escapes server_dir: {name!r}")
    if path.resolve() == base or path.is_symlink():
        raise ConformanceAssertionError(f"rename_file requires a regular file: {name!r}")
    return path
