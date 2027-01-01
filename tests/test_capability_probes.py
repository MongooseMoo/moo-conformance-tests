"""Questions the harness asks a server about its capabilities."""

from __future__ import annotations

from typing import TypeAlias

import pytest

from moo_conformance.admission import CapabilityProbeError
from moo_conformance.capability_probes import CapabilityProbes
from moo_conformance.moo_types import MooError, MooValue
from moo_conformance.transport import ExecutionResult, MooTransport

Reply: TypeAlias = MooValue | MooError | OSError


class ScriptedTransport(MooTransport):
    """Answers each program from a table: a value, a MOO error, or a lost connection."""

    def __init__(self, replies: dict[str, Reply]) -> None:
        self.replies = replies
        self.executed: list[str] = []
        self.current_user = "programmer"

    def connect(self, user: str = "programmer") -> None:
        self.current_user = user

    def disconnect(self) -> None:
        pass

    def switch_user(self, user: str = "programmer") -> None:
        self.current_user = user

    def execute(self, code: str) -> ExecutionResult:
        assert self.current_user == "wizard"
        self.executed.append(code)
        reply = self.replies[code]
        if isinstance(reply, OSError):
            raise reply
        if isinstance(reply, MooError):
            return ExecutionResult(success=False, error=reply)
        return ExecutionResult(success=True, value=reply)


INFO = 'return function_info("log");'
FEATURES = 'return server_version("features");'
DOTTED = 'return server_version("options.X");'
SLASHED = 'return server_version("options/X");'


def probes(**replies: Reply) -> CapabilityProbes:
    names = {"info": INFO, "features": FEATURES, "dotted": DOTTED, "slashed": SLASHED}
    names["version"] = "return server_version();"
    return CapabilityProbes(
        ScriptedTransport({names[key]: value for key, value in replies.items()})
    )


@pytest.mark.parametrize(
    ("builtin", "reply", "present"),
    [
        ("log", ["log", 1, 2, [2]], True),
        ("log", MooError.E_INVARG, False),
        ("log/2", ["log", 1, 2, [2]], True),
        ("log/3", ["log", 1, 2, [2]], False),
        ("log/9", ["log", 1, -1, [2]], True),
    ],
)
def test_has_builtin(builtin: str, reply: Reply, present: bool) -> None:
    assert probes(info=reply).has_builtin(builtin) is present


@pytest.mark.parametrize(
    "reply", [MooError.E_PERM, OSError("connection lost")], ids=["refused", "disconnected"]
)
def test_an_unanswered_probe_is_an_error_and_is_asked_again(reply: Reply) -> None:
    transport = ScriptedTransport({INFO: reply})
    capability = CapabilityProbes(transport)
    with pytest.raises(CapabilityProbeError, match="Failed to probe builtin log"):
        capability.has_builtin("log")

    transport.replies[INFO] = ["log", 1, 2, [2]]
    assert capability.has_builtin("log") is True


def test_answers_are_remembered_until_reset() -> None:
    transport = ScriptedTransport({INFO: ["log", 1, 2, [2]], FEATURES: ["fork"]})
    capability = CapabilityProbes(transport)
    for _ in range(2):
        assert capability.has_builtin("log")
        assert capability.has_feature("fork")
        assert not capability.has_feature("tasks")
    assert transport.executed == [INFO, FEATURES]

    capability.reset()
    assert capability.has_builtin("log")
    assert transport.executed == [INFO, FEATURES, INFO]


@pytest.mark.parametrize(
    ("replies", "present"),
    [
        ({"dotted": "ON"}, True),
        ({"dotted": "OFF"}, False),
        ({"dotted": "#-1"}, False),
        ({"dotted": MooError.E_INVARG, "slashed": "ON"}, True),
    ],
)
def test_has_option_reads_either_engine_spelling(replies: dict[str, Reply], present: bool) -> None:
    assert probes(**replies).has_option("X") is present


@pytest.mark.parametrize(
    "replies",
    [
        {"dotted": 5},
        {"dotted": MooError.E_PERM},
        {"dotted": MooError.E_INVARG, "slashed": MooError.E_INVARG},
    ],
)
def test_has_option_rejects_an_unclear_answer(replies: dict[str, Reply]) -> None:
    with pytest.raises(CapabilityProbeError, match="option X"):
        probes(**replies).has_option("X")


def test_a_declared_capability_is_not_probed() -> None:
    declared = {"feature.maps": False, "option.X": True}

    assert probes().has_feature("maps", declared) is False
    assert probes().has_option("X", declared) is True
    with pytest.raises(CapabilityProbeError, match="must be boolean"):
        probes().has_option("X", {"option.X": "yes"})


@pytest.mark.parametrize(
    ("reply", "version"), [("2.7.1_2", (2, 7, 1)), ("2.10.0", (2, 10, 0)), ("1.8.3+x", (1, 8, 3))]
)
def test_server_version(reply: str, version: tuple[int, int, int]) -> None:
    assert probes(version=reply).server_version() == version


@pytest.mark.parametrize("reply", ["v2", "2.7", 2, MooError.E_PERM])
def test_server_version_rejects_an_unknown_form(reply: Reply) -> None:
    with pytest.raises(CapabilityProbeError, match="server version"):
        probes(version=reply).server_version()
