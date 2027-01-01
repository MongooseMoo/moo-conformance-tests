"""Parsing of each step action, and the errors for malformed ones."""

from __future__ import annotations

from typing import Any

import pytest

from moo_conformance.schema import (
    STEP_ACTIONS,
    AllocatePort,
    Chmod,
    FileAssertion,
    LogAssertion,
    NewConnection,
    ReadConnection,
    RenameFile,
    RestartServer,
    SendBytesOnConnection,
    SendOnConnection,
    VerbSetup,
    WaitForServerExit,
    WriteFile,
    WriteStdin,
    validate_test_suite,
)
from moo_conformance.schema import (
    TestStep as MooTestStep,
)


def parse_step(step: dict[str, Any]) -> MooTestStep:
    """Parse one step as the only step of a suite's only test."""
    suite = validate_test_suite({"name": "suite", "tests": [{"name": "case", "steps": [step]}]})
    return suite.tests[0].steps[0]


# Every action: what YAML gives it, and what it parses to.
ACTIONS: list[tuple[str, object, object]] = [
    ("run", "return 1;", "return 1;"),
    ("run", 1, "1"),
    ("command", "look", "look"),
    (
        "verb_setup",
        {"object": "#0", "name": "x", "args": ["this", "none", "this"], "code": "return 1;"},
        VerbSetup(object="#0", name="x", args=["this", "none", "this"], code="return 1;"),
    ),
    ("allocate_port", "p", AllocatePort(capture="p")),
    (
        "allocate_port",
        {"reserve_before_start": True},
        AllocatePort(capture="port", reserve_before_start=True),
    ),
    ("new_connection", "c", NewConnection(capture="c")),
    ("new_connection", {"port": "{p}"}, NewConnection(capture="conn", port="{p}")),
    ("send", {"connection": "c", "text": "hi"}, SendOnConnection(text="hi", connection="c")),
    (
        "send_bytes",
        {"connection": "c", "hex": "ff", "repeat": 3},
        SendBytesOnConnection(hex="ff", connection="c", repeat=3),
    ),
    ("read_connection", "c", ReadConnection(connection="c")),
    ("close_connection", "c", "c"),
    ("wait", 0, 0),
    ("assert_log", {"contains": "x", "timeout_ms": 5}, LogAssertion(contains="x", timeout_ms=5)),
    ("assert_file", {"path": "out", "exists": False}, FileAssertion(path="out", exists=False)),
    ("write_file", {"path": "in", "content": ""}, WriteFile(path="in", content="")),
    ("write_stdin", "x", WriteStdin(text="x")),
    ("restart_server", None, RestartServer()),
    ("restart_server", {"down_ms": 5, "arguments": ["-x"]}, RestartServer(0, 5, arguments=["-x"])),
    (
        "wait_for_server_exit",
        {"timeout_ms": 9, "exit_code": 0},
        WaitForServerExit(timeout_ms=9, exit_code=0),
    ),
    ("signal_server", "SIGUSR2", "SIGUSR2"),
    ("rename_file", {"path": "a", "to": "b"}, RenameFile(path="a", to="b")),
    ("chmod", {"path": "a", "mode": "640"}, Chmod(path="a", mode=0o640)),
]


@pytest.mark.parametrize(("action", "payload", "parsed"), ACTIONS)
def test_step_action(action: str, payload: object, parsed: object) -> None:
    step = parse_step({action: payload})

    assert step.action == action
    assert getattr(step, action) == parsed


def test_every_step_action_is_covered() -> None:
    assert {action for action, _, _ in ACTIONS} == set(STEP_ACTIONS)


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ({}, "must have an action field"),
        ({"run": "1", "wait": 1}, "exactly one action field"),
        ({"run": ["1"]}, "run must be a string"),
        ({"run": "1", "capture": 1}, "capture must be a string"),
        ({"wait": -1}, "wait must be"),
        ({"wait": True}, "wait must be"),
        ({"send": {"connection": "c"}}, "must specify text"),
        ({"send_bytes": {"connection": "c", "hex": 255}}, "hex must be a string"),
        ({"new_connection": {"port": 1.5}}, "port must be a port number or a captured variable"),
        ({"allocate_port": {"reserve_before_start": "yes"}}, "must be a boolean"),
        ({"assert_file": {"path": "x", "exists": False, "contains": "y"}}, "cannot inspect"),
        ({"restart_server": {"reset_db": True, "checkpoint_timeout_ms": 1}}, "cannot be combined"),
        ({"signal_server": "SIGNOPE"}, "must be a named POSIX signal"),
        ({"rename_file": {"path": "a", "to": ""}}, "requires nonempty path and to"),
        ({"chmod": {"path": "a", "mode": 600}}, "three-digit octal string"),
    ],
)
def test_malformed_step_is_rejected(step: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_step(step)
