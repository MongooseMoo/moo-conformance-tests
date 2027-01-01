"""Checks of a command's result or output against what a test expects."""

from __future__ import annotations

import re
from collections.abc import Callable

from .moo_literals import object_number, value_to_moo
from .moo_types import MooValue
from .schema import Expectation, OutputExpect
from .transport import ExecutionResult

Execute = Callable[[str], ExecutionResult]


class ConformanceAssertionError(AssertionError):
    """The server did not do what a conformance test expects."""


def values_equal(expected: object, actual: object) -> bool:
    """Compare two MOO values.

    ``#2`` equals the number 2, and an expected float allows a difference below
    1e-9. Lists and maps compare their elements by the same rules.
    """
    if isinstance(expected, list) and isinstance(actual, list):
        return len(expected) == len(actual) and all(map(values_equal, expected, actual))
    if isinstance(expected, dict) and isinstance(actual, dict):
        return _maps_equal(expected, actual)
    if isinstance(expected, float) and isinstance(actual, (int, float)):
        return abs(expected - actual) < 1e-9
    return _scalars_equal(expected, actual)


def _maps_equal(expected: dict[object, object], actual: dict[object, object]) -> bool:
    """Pair each expected key with its own actual key, the same spelling first."""
    if len(expected) != len(actual):
        return False
    unpaired = dict(actual)
    for key in sorted(expected, key=lambda key: key not in actual):
        match = key if key in unpaired else None
        if match is None:
            match = next((other for other in unpaired if _scalars_equal(key, other)), None)
        if match is None or not values_equal(expected[key], unpaired.pop(match)):
            return False
    return True


def _scalars_equal(expected: object, actual: object) -> bool:
    if isinstance(expected, str) and isinstance(actual, int):
        return object_number(expected) == actual
    if isinstance(expected, int) and isinstance(actual, str):
        return expected == object_number(actual)
    return expected == actual


def moo_type_name(value: object) -> str:
    """The name ``expect.type`` uses for a value's MOO type."""
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "map"
    if not isinstance(value, str):
        return "unknown"
    if value == "*anonymous*" or value.startswith("anon:#"):
        return "anon"
    if value.startswith("*") and object_number(value[1:]) is not None:
        return "anon"
    if object_number(value) is not None:
        return "obj"
    return "err" if value.startswith("E_") else "str"


def verify_expectation(
    expect: Expectation, result: ExecutionResult, context: str, execute: Execute
) -> None:
    """Enforce every assertion ``expect`` makes about an execution result.

    Args:
        context: What ran, for error messages
        execute: Runs MOO code, to evaluate a ``satisfies`` predicate

    Raises:
        ConformanceAssertionError: If any assertion does not hold
    """
    if expect.output is not None:
        raise ConformanceAssertionError(f"{context} result expectation cannot contain output")

    if expect.error is not None:
        _verify_error(expect.error, result, context)
        if expect.match is not None:
            _verify_match(expect.match, result.error_message or str(result.error), context)
    elif not result.success:
        _verify_failure_text(expect, result, context)
    elif expect.match is not None:
        _verify_match(expect.match, result.value, context)

    if result.success or expect.error is not None:
        _verify_value(expect, result.value, context)
        if expect.satisfies is not None:
            _verify_satisfies(expect.satisfies, result.value, context, execute)
    if expect.notifications is not None:
        _verify_notifications(expect.notifications, result.notifications, context)


def verify_output(expected: OutputExpect, actual: list[str], context: str) -> None:
    """Enforce every assertion ``expected`` makes about lines a connection received."""
    joined = "\n".join(actual)
    if isinstance(expected.exact, list) and actual != expected.exact:
        raise ConformanceAssertionError(
            f"{context} expected output lines {expected.exact!r}, but got {actual!r}"
        )
    if isinstance(expected.exact, str) and joined != expected.exact:
        raise ConformanceAssertionError(
            f"{context} expected output {expected.exact!r}, but got {joined!r}"
        )
    if expected.match is not None and not re.search(expected.match, joined):
        raise ConformanceAssertionError(
            f"{context} pattern {expected.match!r} not found in output {joined!r}"
        )
    if expected.contains is not None and expected.contains not in joined:
        raise ConformanceAssertionError(
            f"{context} expected output to contain {expected.contains!r}, but got {joined!r}"
        )


def _verify_failure_text(expect: Expectation, result: ExecutionResult, context: str) -> None:
    """Accept a failure only when ``match`` alone describes its non-MOO error text."""
    checks_value = any(
        value is not None
        for value in (expect.value, expect.type, expect.contains, expect.range, expect.satisfies)
    )
    if checks_value or expect.match is None or not result.error_message:
        raise ConformanceAssertionError(
            f"{context} expected success but got error: {result.error or result.error_message}"
        )
    _verify_match(expect.match, result.error_message, context)


def _verify_error(expected: str, result: ExecutionResult, context: str) -> None:
    if result.success:
        raise ConformanceAssertionError(
            f"Test '{context}' expected error {expected}, "
            f"but got success with value: {result.value!r}"
        )
    if result.error is None:
        raise ConformanceAssertionError(
            f"Test '{context}' expected error {expected}, "
            f"but got non-MOO error: {result.error_message}"
        )
    if result.error.value != expected:
        raise ConformanceAssertionError(
            f"Test '{context}' expected error {expected}, but got {result.error.value}"
        )


def _verify_value(expect: Expectation, actual: MooValue, context: str) -> None:
    if expect.value is not None and not values_equal(expect.value, actual):
        raise ConformanceAssertionError(
            f"Test '{context}' expected value {expect.value!r}, but got {actual!r}"
        )
    if expect.type is not None and moo_type_name(actual) != expect.type:
        raise ConformanceAssertionError(
            f"Test '{context}' expected type {expect.type}, "
            f"but got {moo_type_name(actual)} (value: {actual!r})"
        )
    if expect.contains is not None:
        _verify_contains(expect.contains, actual, context)
    if expect.range is not None:
        _verify_range(expect.range, actual, context)


def _verify_match(pattern: str, actual: MooValue, context: str) -> None:
    """Find a pattern in a string, or in at least one element of a list."""
    if isinstance(actual, list):
        if not any(re.search(pattern, str(item)) for item in actual):
            raise ConformanceAssertionError(
                f"Test '{context}' pattern {pattern!r} not found in any element of {actual!r}"
            )
    elif not isinstance(actual, str):
        raise ConformanceAssertionError(
            f"Test '{context}' expected string or list for match, "
            f"but got {type(actual).__name__}: {actual!r}"
        )
    elif not re.search(pattern, actual):
        raise ConformanceAssertionError(
            f"Test '{context}' pattern {pattern!r} not found in {actual!r}"
        )


def _verify_contains(expected: MooValue, actual: MooValue, context: str) -> None:
    """Find an element of a list, a key of a map, or part of a string."""
    if isinstance(actual, list):
        found, kind, item = expected in actual, "list", ""
    elif isinstance(actual, dict):
        found, kind, item = expected in list(actual), "map", "key "
    elif isinstance(actual, str):
        found, kind, item = isinstance(expected, str) and expected in actual, "string", ""
    else:
        raise ConformanceAssertionError(
            f"Test '{context}' contains check requires list, map, or string, "
            f"but got {type(actual).__name__}"
        )
    if not found:
        raise ConformanceAssertionError(
            f"Test '{context}' expected {kind} to contain {item}{expected!r}, "
            f"but {kind} is {actual!r}"
        )


def _verify_range(bounds: list[float], actual: MooValue, context: str) -> None:
    if not isinstance(actual, (int, float)):
        raise ConformanceAssertionError(
            f"Test '{context}' range check requires numeric value, "
            f"but got {type(actual).__name__}: {actual!r}"
        )
    low, high = bounds
    if not low <= actual <= high:
        raise ConformanceAssertionError(
            f"Test '{context}' expected value in range [{low}, {high}], but got {actual}"
        )


def _verify_notifications(expected: list[str], actual: list[dict[str, str]], context: str) -> None:
    messages = [notification.get("message", "") for notification in actual]
    for wanted in expected:
        if not any(wanted in message for message in messages):
            raise ConformanceAssertionError(
                f"Test '{context}' expected notification {wanted!r}, but only got: {messages}"
            )


def _verify_satisfies(predicate: str, actual: MooValue, context: str, execute: Execute) -> None:
    """Evaluate a MOO predicate with ``__actual__`` bound to the result."""
    if "__actual__" not in predicate:
        raise ConformanceAssertionError(
            f"Test '{context}' satisfies predicate must reference __actual__: {predicate!r}"
        )
    if _contains_anonymous_object(actual):
        raise ConformanceAssertionError(
            f"Test '{context}' satisfies result cannot be round-tripped to MOO: {actual!r}"
        )
    result = execute(f"__actual__ = {value_to_moo(actual)}; return !(!({predicate}));")
    if not result.success:
        raise ConformanceAssertionError(
            f"Test '{context}' satisfies predicate {predicate!r} failed: "
            f"{result.error or result.error_message}"
        )
    if result.value != 1:
        raise ConformanceAssertionError(
            f"Test '{context}' result {actual!r} does not satisfy predicate {predicate!r}"
        )


def _contains_anonymous_object(value: object) -> bool:
    if isinstance(value, list):
        return any(map(_contains_anonymous_object, value))
    if isinstance(value, dict):
        return any(map(_contains_anonymous_object, [*value, *value.values()]))
    return moo_type_name(value) == "anon"
