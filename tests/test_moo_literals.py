"""Conversion between MOO literal text and Python values."""

from __future__ import annotations

import pytest

from moo_conformance.moo_literals import object_number, parse_moo_literal, value_to_moo
from moo_conformance.moo_types import MooValue


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("42", 42),
        (" -7 ", -7),
        ("1.5", 1.5),
        ("-2.5e-10", -2.5e-10),
        ('""', ""),
        (r'"a\"b\\c"', 'a"b\\c'),
        (r'"line\nnext\ttab"', "line\nnext\ttab"),
        ("#-1", "#-1"),
        ("#2  (Wizard)", "#2"),
        ("*#12", "*#12"),
        ("*anonymous*", "*anonymous*"),
        ("E_PERM", "E_PERM"),
        ("{}", []),
        ("{1, {2, {}}, 3}", [1, [2, []], 3]),
        ('{"a, b", "}"}', ["a, b", "}"]),
        (r'{"quote \", comma", 1}', ['quote ", comma', 1]),
        ("[]", {}),
        ('["a" -> 1, 2 -> {3, 4}]', {"a": 1, 2: [3, 4]}),
        ('["x -> y" -> ["z" -> 1]]', {"x -> y": {"z": 1}}),
        ("not a literal", "not a literal"),
    ],
)
def test_parse_moo_literal(text: str, value: MooValue) -> None:
    parsed = parse_moo_literal(text)

    assert parsed == value
    assert type(parsed) is type(value)


@pytest.mark.parametrize("text", ["[{1} -> 2]", '[["a" -> 1] -> 2]'])
def test_a_list_or_map_cannot_be_a_map_key(text: str) -> None:
    with pytest.raises(ValueError, match="MOO map key cannot be a list or map"):
        parse_moo_literal(text)


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (True, "1"),
        (False, "0"),
        ("#5", "#5"),
        ("#five", '"#five"'),
        ("E_TYPE", "E_TYPE"),
        ("E_type", '"E_type"'),
        ('say "hi" \\', r'"say \"hi\" \\"'),
        ([1, "a", ["#1"]], '{1, "a", {#1}}'),
        ({"k": 1, 2: []}, '["k" -> 1, 2 -> {}]'),
    ],
)
def test_value_to_moo(value: object, text: str) -> None:
    assert value_to_moo(value) == text


@pytest.mark.parametrize(
    "value",
    [
        0,
        -1.25,
        "",
        'quotes " and \\ backslashes \\"',
        "commas, {braces} [and] -> arrows",
        "#3",
        "E_RANGE",
        [1, [2.5, "x"], {"a": [{}]}],
        {1: "one", "#1": "object one", "two": {"nested": []}},
    ],
)
def test_a_rendered_value_parses_back_to_itself(value: MooValue) -> None:
    assert parse_moo_literal(value_to_moo(value)) == value


@pytest.mark.parametrize(
    ("text", "number"),
    [("#0", 0), ("#-1", -1), ("#12", 12), ("12", None), ("#", None), ("#x", None), ("*#1", None)],
)
def test_object_number(text: str, number: int | None) -> None:
    assert object_number(text) == number
