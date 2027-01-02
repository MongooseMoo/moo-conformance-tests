"""Files a test changes or reads in the server's directory, and database swaps."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from moo_conformance.expectations import ConformanceAssertionError
from moo_conformance.file_evidence import (
    excerpt,
    open_confined_file,
    read_stable_file,
    verify_file_content,
)
from moo_conformance.schema import FileAssertion
from moo_conformance.server import _WorkingDatabase
from moo_conformance.server_files import rename_file, write_file


def test_write_file_creates_parent_directories(tmp_path: Path) -> None:
    write_file(str(tmp_path), "a/b.txt", "text", "case")

    assert (tmp_path / "a" / "b.txt").read_text(encoding="utf-8") == "text"


def test_write_file_cannot_leave_the_server_directory(tmp_path: Path) -> None:
    server_dir = tmp_path / "server"
    server_dir.mkdir()

    with pytest.raises(ConformanceAssertionError, match="outside server directory"):
        write_file(str(server_dir), "../escaped.txt", "text", "case")
    assert not (tmp_path / "escaped.txt").exists()


def test_rename_file_moves_a_file(tmp_path: Path) -> None:
    (tmp_path / "old").write_text("data", encoding="utf-8")

    rename_file(str(tmp_path), "old", "new")

    assert (tmp_path / "new").read_text(encoding="utf-8") == "data"
    assert not (tmp_path / "old").exists()


@pytest.mark.parametrize(
    ("source", "destination", "message"),
    [
        ("missing", "new", "source is not a regular file"),
        ("directory", "new", "source is not a regular file"),
        ("old", "taken", "destination exists"),
        ("old", "../new", "escapes server_dir"),
        ("../old", "new", "escapes server_dir"),
        ("old", ".", "requires a regular file"),
    ],
)
def test_rename_file_refuses(tmp_path: Path, source: str, destination: str, message: str) -> None:
    (tmp_path / "directory").mkdir()
    for name in ("old", "taken"):
        (tmp_path / name).write_text(name, encoding="utf-8")

    with pytest.raises(ConformanceAssertionError, match=message):
        rename_file(str(tmp_path), source, destination)
    assert (tmp_path / "old").read_text(encoding="utf-8") == "old"
    assert (tmp_path / "taken").read_text(encoding="utf-8") == "taken"


def test_a_confined_file_is_read_through_its_descriptor(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "out").write_bytes(b"one\r\ntwo")

    descriptor, path = open_confined_file(str(tmp_path), "logs\\out", "case")
    try:
        data, _ = read_stable_file(descriptor, path, "case")
    finally:
        os.close(descriptor)

    assert path == "logs/out"
    assert data == b"one\r\ntwo"


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("", "unsafe relative path"),
        ("../out", "unsafe relative path"),
        ("a//out", "unsafe relative path"),
        ("C:out", "unsafe relative path"),
        ("/out", "unsafe relative path"),
        ("directory", "not a regular file"),
        ("file/out", "not a directory"),
    ],
)
def test_open_confined_file_refuses(tmp_path: Path, path: str, message: str) -> None:
    (tmp_path / "directory").mkdir()
    (tmp_path / "file").touch()

    with pytest.raises(ConformanceAssertionError, match=message):
        open_confined_file(str(tmp_path), path, "case")


def test_verify_file_content(tmp_path: Path) -> None:
    (tmp_path / "reference").write_bytes(b"abcd")
    root = str(tmp_path)
    same = FileAssertion(path="out", equals_file="reference")

    verify_file_content(b"abcd", same, root, "case")
    verify_file_content(b"abcd", FileAssertion(path="out", contains="bc"), None, "case")
    with pytest.raises(ConformanceAssertionError, match="first mismatch offset 2, actual length 3"):
        verify_file_content(b"abX", same, root, "case")
    with pytest.raises(ConformanceAssertionError, match="first mismatch offset 4, actual length 5"):
        verify_file_content(b"abcde", same, root, "case")
    with pytest.raises(ConformanceAssertionError, match="use --server-db-dir"):
        verify_file_content(b"abcd", same, None, "case")
    with pytest.raises(ConformanceAssertionError, match="to contain 'x'"):
        verify_file_content(b"abcd", FileAssertion(path="out", contains="x"), None, "case")


def test_excerpt_shortens_only_long_text() -> None:
    assert excerpt("short") == "short"
    assert excerpt("x" * 600) == "x" * 500 + "... (600 characters total)"


@pytest.fixture
def databases(tmp_path: Path) -> tuple[Path, Path]:
    """A working database and the source that will replace it."""
    working, source = tmp_path / "working.db", tmp_path / "source.db"
    working.write_text("old", encoding="utf-8")
    source.write_text("new", encoding="utf-8")
    return working, source


def contents(directory: Path) -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in directory.iterdir()}


def test_a_committed_database_replaces_the_working_one(
    tmp_path: Path, databases: tuple[Path, Path]
) -> None:
    working, source = databases
    swap = _WorkingDatabase(working, working)
    swap.copy_from(source)
    swap.commit()

    assert contents(tmp_path) == {"working.db": "new", "source.db": "new"}


def test_a_rolled_back_database_restores_the_working_one(
    tmp_path: Path, databases: tuple[Path, Path]
) -> None:
    working, source = databases
    swap = _WorkingDatabase(working, working)
    swap.copy_from(source)
    swap.roll_back()

    assert contents(tmp_path) == {"working.db": "old", "source.db": "new"}


@pytest.mark.parametrize("keep", [True, False])
def test_a_database_under_a_new_name(
    tmp_path: Path, databases: tuple[Path, Path], keep: bool
) -> None:
    working, source = databases
    swap = _WorkingDatabase(tmp_path / "second.db", working)
    swap.copy_from(source)
    assert contents(tmp_path)["working.db"] == "old"
    if keep:
        swap.commit()
    else:
        swap.roll_back()

    kept = {"second.db": "new"} if keep else {"working.db": "old"}
    assert contents(tmp_path) == {**kept, "source.db": "new"}


def test_a_missing_source_leaves_the_working_database_alone(
    tmp_path: Path, databases: tuple[Path, Path]
) -> None:
    working, source = databases
    source.unlink()
    swap = _WorkingDatabase(working, working)
    with pytest.raises(FileNotFoundError):
        swap.copy_from(source)
    swap.roll_back()

    assert contents(tmp_path) == {"working.db": "old"}
