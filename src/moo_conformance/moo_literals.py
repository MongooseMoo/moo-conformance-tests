"""Conversion between MOO literal text and Python values.

MOO integers, floats, lists and maps become the matching Python types. Object
numbers (``#8``, ``*#8``, ``*anonymous*``) and error codes (``E_PERM``) stay
strings, because Python has no type that tells them apart from other values.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from .moo_types import MooKey, MooValue

_INTEGER_RE = re.compile(r"-?\d+")
_FLOAT_RE = re.compile(r"-?\d+\.\d+([eE][-+]?\d+)?")
# ToastStunt may follow an object number with its name: ``#2  (Wizard)``.
_OBJECT_RE = re.compile(r"(#-?\d+)(?:\s+\(.+\))?")
_STRING_ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}


def parse_moo_literal(text: str) -> MooValue:
    """Parse a MOO literal; text that is not one is returned stripped."""
    text = text.strip()
    if _INTEGER_RE.fullmatch(text):
        return int(text)
    if _FLOAT_RE.fullmatch(text):
        return float(text)
    if match := _OBJECT_RE.fullmatch(text):
        return match.group(1)
    if text.startswith('"') and text.endswith('"'):
        return _parse_string(text)
    if text.startswith("{") and text.endswith("}"):
        return [parse_moo_literal(element) for element in _split_elements(text[1:-1].strip())]
    if text.startswith("[") and text.endswith("]"):
        return _parse_map(text[1:-1].strip())
    return text


def quote_moo_string(text: str) -> str:
    """Render text as a MOO string literal."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def value_to_moo(value: object) -> str:
    """Render a Python value as a MOO literal.

    Strings that spell an object number or an error code are left unquoted.
    """
    if isinstance(value, str):
        if is_object_number(value) or (value.startswith("E_") and value.isupper()):
            return value
        return quote_moo_string(value)
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, list):
        return "{" + ", ".join(value_to_moo(item) for item in value) + "}"
    if isinstance(value, dict):
        pairs = (f"{value_to_moo(key)} -> {value_to_moo(item)}" for key, item in value.items())
        return "[" + ", ".join(pairs) + "]"
    return str(value)


def object_number(text: str) -> int | None:
    """The number in a ``#N`` object reference, or None for any other string."""
    if not text.startswith("#"):
        return None
    try:
        return int(text[1:])
    except ValueError:
        return None


def is_object_number(text: str) -> bool:
    return object_number(text) is not None


def _parse_string(text: str) -> str:
    inner = text[1:-1]
    result: list[str] = []
    index = 0
    while index < len(inner):
        char = inner[index]
        if char == "\\" and index + 1 < len(inner):
            index += 1
            char = _STRING_ESCAPES.get(inner[index], inner[index])
        result.append(char)
        index += 1
    return "".join(result)


def _parse_map(text: str) -> dict[MooKey, MooValue]:
    """Parse ``key -> value, key -> value``; an element without ``->`` is dropped."""
    result: dict[MooKey, MooValue] = {}
    for element in _split_elements(text):
        arrow = next(
            (index for index in _top_level_indexes(element) if element.startswith("->", index)),
            None,
        )
        if arrow is None:
            continue
        key = parse_moo_literal(element[:arrow])
        if not isinstance(key, (str, int, float)):
            raise ValueError(f"MOO map key cannot be a list or map: {element[:arrow].strip()}")
        result[key] = parse_moo_literal(element[arrow + 2 :])
    return result


def _split_elements(text: str) -> list[str]:
    """Split at the commas that are outside strings, lists and maps."""
    elements: list[str] = []
    start = 0
    for index in _top_level_indexes(text):
        if text[index] == ",":
            elements.append(text[start:index])
            start = index + 1
    if start < len(text):
        elements.append(text[start:])
    return elements


def _top_level_indexes(text: str) -> Iterator[int]:
    """Yield the positions in ``text`` outside every string, list and map."""
    depth = 0
    in_string = False
    escaped = False
    for index, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
        elif depth == 0:
            yield index
