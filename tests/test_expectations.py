"""Checks of results and output against what a test expects."""

from __future__ import annotations

from typing import Any

import pytest

from moo_conformance.expectations import (
    ConformanceAssertionError,
    moo_type_name,
    values_equal,
    verify_expectation,
    verify_output,
)
from moo_conformance.moo_types import MooError
from moo_conformance.schema import Expectation, OutputExpect
from moo_conformance.transport import ExecutionResult


def no_execution(code: str) -> ExecutionResult:
    raise AssertionError(f"unexpected execution of {code!r}")


def succeeded(value: Any) -> ExecutionResult:
    return ExecutionResult(success=True, value=value)


def failed(error: MooError | None, message: str = "") -> ExecutionResult:
    return ExecutionResult(success=False, error=error, error_message=message or None)


@pytest.mark.parametrize(
    ("expected", "actual", "equal"),
    [
        (1, 1, True),
        (1, 2, False),
        ("#2", 2, True),
        (2, "#2", True),
        ("#2", 3, False),
        ("2", 2, False),
        ("E_PERM", MooError.E_PERM, True),
        (0.3, 0.1 + 0.2, True),
        (0.3, 0.3001, False),
        (1, 1.0, True),
        ([1, ["#2"]], [1, [2]], True),
        ([1], [1, 2], False),
        ([], {}, False),
        ({"a": [1]}, {"a": [1]}, True),
        ({"a": 1}, {"a": 2}, False),
        ({"a": 1}, {"b": 1}, False),
        ({"a": 1}, {"a": 1, "b": 2}, False),
        ({"#1": "x"}, {1: "x"}, True),
        # #1 and 1 are different keys, whichever order the server lists them in.
        ({"#1": "object", 1: "number"}, {1: "number", "#1": "object"}, True),
        ({"#1": "object", 1: "number"}, {1: "object", "#1": "number"}, False),
        # Two expected keys cannot both be satisfied by one actual key.
        ({"#1": "x", 1: "x"}, {1: "x", 2: "x"}, False),
    ],
)
def test_values_equal(expected: object, actual: object, equal: bool) -> None:
    assert values_equal(expected, actual) is equal


@pytest.mark.parametrize(
    ("value", "name"),
    [
        (True, "bool"),
        (1, "int"),
        (1.0, "float"),
        ([], "list"),
        ({}, "map"),
        ("text", "str"),
        ("#1", "obj"),
        ("#x", "str"),
        ("*#4", "anon"),
        ("anon:#4", "anon"),
        ("*anonymous*", "anon"),
        ("*bold*", "str"),
        ("E_PERM", "err"),
        (None, "unknown"),
    ],
)
def test_moo_type_name(value: object, name: str) -> None:
    assert moo_type_name(value) == name


@pytest.mark.parametrize(
    ("expect", "result"),
    [
        (Expectation(value=[1, "a"]), succeeded([1, "a"])),
        (Expectation(type="obj"), succeeded("#1")),
        (Expectation(match="^ab"), succeeded("abc")),
        (Expectation(match="b"), succeeded(["a", "b"])),
        (Expectation(contains=2), succeeded([1, 2])),
        (Expectation(contains="k"), succeeded({"k": 1})),
        (Expectation(contains="ell"), succeeded("hello")),
        (Expectation(range=[1, 2]), succeeded(2)),
        (Expectation(error="E_PERM"), failed(MooError.E_PERM)),
        (Expectation(error="E_PERM", match="denied"), failed(MooError.E_PERM, "denied")),
        # A parse failure has text but no MOO error code.
        (Expectation(match="syntax"), failed(None, "syntax error")),
    ],
)
def test_verify_expectation_accepts(expect: Expectation, result: ExecutionResult) -> None:
    verify_expectation(expect, result, "case", no_execution)


@pytest.mark.parametrize(
    ("expect", "result", "message"),
    [
        (Expectation(value=1), succeeded(2), "expected value 1, but got 2"),
        (Expectation(type="int"), succeeded("1"), "expected type int, but got str"),
        (Expectation(match="^b"), succeeded("abc"), "pattern '\\^b' not found in 'abc'"),
        (Expectation(match="c"), succeeded(["a"]), "not found in any element"),
        (Expectation(match="1"), succeeded(1), "expected string or list for match"),
        (Expectation(contains=3), succeeded([1]), "expected list to contain 3"),
        (Expectation(contains="k"), succeeded({}), "expected map to contain key 'k'"),
        (Expectation(contains=1), succeeded("1"), "expected string to contain 1"),
        (Expectation(contains=1), succeeded(1), "requires list, map, or string"),
        (Expectation(range=[1, 2]), succeeded(3), r"in range \[1, 2\], but got 3"),
        (Expectation(range=[1, 2]), succeeded("1"), "requires numeric value"),
        (Expectation(error="E_PERM"), succeeded(0), "expected error E_PERM, but got success"),
        (Expectation(error="E_PERM"), failed(MooError.E_TYPE), "but got E_TYPE"),
        (Expectation(error="E_PERM"), failed(None, "timeout"), "non-MOO error: timeout"),
        (Expectation(value=1), failed(MooError.E_TYPE), "expected success but got error"),
        (Expectation(notifications=["hi"]), succeeded(0), "expected notification 'hi'"),
        (Expectation(satisfies="1"), succeeded(0), "must reference __actual__"),
        (Expectation(output=OutputExpect(exact="")), succeeded(0), "cannot contain output"),
    ],
)
def test_verify_expectation_rejects(
    expect: Expectation, result: ExecutionResult, message: str
) -> None:
    with pytest.raises(ConformanceAssertionError, match=message):
        verify_expectation(expect, result, "case", no_execution)


@pytest.mark.parametrize(
    ("expected", "lines"),
    [
        (OutputExpect(exact="a\nb"), ["a", "b"]),
        (OutputExpect(exact=["a", "b"]), ["a", "b"]),
        (OutputExpect(exact=""), []),
        (OutputExpect(match="^b"), ["bc"]),
        (OutputExpect(contains="a\nb"), ["a", "b"]),
    ],
)
def test_verify_output_accepts(expected: OutputExpect, lines: list[str]) -> None:
    verify_output(expected, lines, "case")


@pytest.mark.parametrize(
    ("expected", "lines", "message"),
    [
        (OutputExpect(exact=["a\nb"]), ["a", "b"], "expected output lines"),
        (OutputExpect(exact="a"), ["a", "b"], "expected output 'a'"),
        (OutputExpect(match="^b"), ["a"], "pattern '\\^b' not found in output"),
        (OutputExpect(contains="b"), ["a"], "expected output to contain 'b'"),
    ],
)
def test_verify_output_rejects(expected: OutputExpect, lines: list[str], message: str) -> None:
    with pytest.raises(ConformanceAssertionError, match=message):
        verify_output(expected, lines, "case")
