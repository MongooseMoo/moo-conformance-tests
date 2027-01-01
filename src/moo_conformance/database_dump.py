"""Reader for the suspended task saved in a ToastStunt text database."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TypeAlias, Union

_INTEGER_RE = re.compile(r"-?\d+")


@dataclass(frozen=True)
class DumpedAnonymous:
    object: int


@dataclass(frozen=True)
class DumpedWaif:
    class_object: int
    owner: int


@dataclass(frozen=True)
class DumpedWaifReference:
    """A repeat of a WAIF written earlier in the same database."""

    index: int


@dataclass(frozen=True)
class DumpedMap:
    pairs: list[tuple["DumpedValue", "DumpedValue"]]


DumpedValue: TypeAlias = Union[
    int,
    float,
    str,
    None,
    DumpedAnonymous,
    DumpedWaif,
    DumpedWaifReference,
    DumpedMap,
    list["DumpedValue"],
]


class _Reader:
    """Cursor over the newline-delimited values of a database section."""

    def __init__(self, lines: list[str], index: int) -> None:
        self._lines = lines
        self.index = index

    def line(self, what: str) -> str:
        if self.index >= len(self._lines):
            raise ValueError(f"missing {what}")
        self.index += 1
        return self._lines[self.index - 1]

    def integer(self, what: str = "integer payload") -> int:
        text = self.line(what)
        if _INTEGER_RE.fullmatch(text) is None:
            raise ValueError(f"missing {what}")
        return int(text)

    def value(self) -> DumpedValue:
        """Read one value: its type code, then its payload."""
        kind = self.integer("database value type")
        if kind in {0, 1, 3, 7, 8, 14}:
            return self.integer()
        if kind == 2:
            return self.line("string payload")
        if kind in {5, 6}:
            return None
        if kind == 9:
            text = self.line("float payload")
            try:
                return float(text)
            except ValueError as exc:
                raise ValueError("invalid float payload") from exc
        if kind == 4:
            return [self.value() for _ in range(self.integer())]
        if kind == 10:
            return DumpedMap([(self.value(), self.value()) for _ in range(self.integer())])
        if kind == 12:
            return DumpedAnonymous(self.integer())
        if kind == 13:
            return self._waif()
        raise ValueError(f"unsupported database value type {kind}")

    def _waif(self) -> DumpedWaif | DumpedWaifReference:
        marker = re.fullmatch(r"([cr]) (\d+)", self.line("WAIF payload"))
        if marker is None:
            raise ValueError("invalid WAIF marker")
        if marker.group(1) == "r":
            self._end_waif("unterminated WAIF reference")
            return DumpedWaifReference(int(marker.group(2)))
        waif = DumpedWaif(class_object=self.integer(), owner=self.integer())
        self.integer()  # property-definition count; serialized values are -1 terminated
        while self.integer() != -1:
            self.value()
        self._end_waif("unterminated WAIF creation")
        return waif

    def _end_waif(self, message: str) -> None:
        if self.index >= len(self._lines) or self._lines[self.index] != ".":
            raise ValueError(message)
        self.index += 1


def parse_suspended_task_state(content: str) -> tuple[DumpedValue, dict[int, int]]:
    """Return the one suspended activation's ``state`` variable and every object's owner."""
    lines = content.splitlines()
    first_object = next(
        (index for index, line in enumerate(lines) if re.fullmatch(r"#\d+", line)),
        len(lines),
    )
    section = _suspended_task_section(lines[:first_object])
    states = [
        variables["state"]
        for index, line in enumerate(section)
        if (marker := re.fullmatch(r"(\d+) variables", line)) is not None
        and "state" in (variables := _activation_variables(section, index + 1, int(marker[1])))
    ]
    if len(states) != 1:
        raise ValueError("expected state in exactly one suspended activation")
    return states[0], _object_owners(lines, first_object)


def _suspended_task_section(lines: list[str]) -> list[str]:
    headers = [
        (index, int(match.group(1)))
        for index, line in enumerate(lines)
        if (match := re.fullmatch(r"(\d+) suspended tasks", line)) is not None
    ]
    if len(headers) != 1 or headers[0][1] != 1:
        raise ValueError("expected exactly one suspended task section")
    start = headers[0][0] + 1
    for end in range(start, len(lines)):
        if re.fullmatch(r"\d+ interrupted tasks", lines[end]) is not None:
            return lines[start:end]
    raise ValueError("suspended task section has no structural end")


def _activation_variables(section: list[str], index: int, count: int) -> dict[str, DumpedValue]:
    """The ``count`` variables at ``index``, or none when no activation record is there.

    A string value can look like the "N variables" header, so the header counts
    only when the variables after it parse and the stack header follows them.
    """
    reader = _Reader(section, index)
    variables: dict[str, DumpedValue] = {}
    try:
        for _ in range(count):
            name = reader.line("activation variable name")
            variables[name] = reader.value()
        stack_header = reader.line("stack header")
    except ValueError:
        return {}
    return variables if re.fullmatch(r"\d+ rt_stack slots in use", stack_header) else {}


def _object_owners(lines: list[str], first_object: int) -> dict[int, int]:
    """Each object's owner: the third line after ``#N``, following its name and flags."""
    owners: dict[int, int] = {}
    for index in range(first_object, len(lines) - 3):
        number = re.fullmatch(r"#(\d+)", lines[index])
        flags, owner = lines[index + 2 : index + 4]
        if number and _INTEGER_RE.fullmatch(flags) and _INTEGER_RE.fullmatch(owner):
            owners[int(number.group(1))] = int(owner)
    return owners
