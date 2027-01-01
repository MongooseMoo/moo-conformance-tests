"""Reader for the suspended task saved in a ToastStunt text database."""

from __future__ import annotations

import pytest

from moo_conformance.database_dump import (
    DumpedAnonymous,
    DumpedMap,
    DumpedValue,
    DumpedWaif,
    DumpedWaifReference,
    parse_suspended_task_state,
)


def database(*state: str, name: str = "state", tasks: int = 1) -> str:
    """A database whose one suspended activation holds one variable."""
    return "\n".join(
        [
            "** LambdaMOO Database, Format Version 17 **",
            f"{tasks} suspended tasks",
            "1 variables",
            name,
            *state,
            "0 rt_stack slots in use",
            "0 interrupted tasks",
            *("#0", "System Object", "16", "3"),
            *("#7", "Child", "0", "-1", "0"),
        ]
    )


@pytest.mark.parametrize(
    ("lines", "value"),
    [
        (["0", "-5"], -5),
        (["1", "12"], 12),
        (["2", "1 variables"], "1 variables"),
        (["2", ""], ""),
        (["5"], None),
        (["9", "1.5"], 1.5),
        (["4", "0"], []),
        (["4", "2", "0", "1", "4", "1", "2", "x"], [1, ["x"]]),
        (["10", "1", "2", "k", "0", "1"], DumpedMap([("k", 1)])),
        (["12", "9"], DumpedAnonymous(9)),
        (["13", "c 0", "5", "3", "1", "0", "2", "property", "-1", "."], DumpedWaif(5, 3)),
        (["13", "r 4", "."], DumpedWaifReference(4)),
    ],
)
def test_reads_every_value_type(lines: list[str], value: DumpedValue) -> None:
    assert parse_suspended_task_state(database(*lines)) == (value, {0: 3, 7: -1})


@pytest.mark.parametrize(
    "lines",
    [
        ["99", "0"],
        ["0", "text"],
        ["9", "text"],
        ["4", "3", "0", "1"],
        ["13", "x 1", "."],
        ["13", "r 4", "0"],
        ["13", "c 0", "5", "3", "0", "-1", "0"],
    ],
)
def test_a_damaged_value_is_not_a_state(lines: list[str]) -> None:
    with pytest.raises(ValueError, match="expected state in exactly one suspended activation"):
        parse_suspended_task_state(database(*lines))


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("", "exactly one suspended task section"),
        (database("0", "1", tasks=2), "exactly one suspended task section"),
        (database("0", "1", name="other"), "state in exactly one suspended activation"),
        ("1 suspended tasks\n1 variables\nstate\n0\n1", "no structural end"),
    ],
)
def test_rejects_a_database_without_one_suspended_state(content: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_suspended_task_state(content)
