"""Closed grammar and skip reasons for conformance admission conditions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .schema import MooTestCase, MooTestSuite

_CONDITION_RE = re.compile(
    r"^(?:(?P<not>not )?(?P<presence>feature|option)|missing (?P<missing>builtin))\."
    r"(?P<name>[A-Za-z0-9][A-Za-z0-9_]*)$"
)
_VERSION_RE = re.compile(r"^(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)$")

SUPPORTED_CONFIG_REQUIREMENTS = frozenset(
    {
        "server_dir",
        "log_file",
        "managed_server",
        "server_db_dir",
        "posix_signals",
        "named_log_file",
        "unprivileged_posix",
    }
)
CONFIG_OPTION_MAP = {
    "server_dir": "--moo-server-dir",
    "log_file": "--moo-log-file",
    "managed_server": "--server-command",
    "server_db_dir": "--server-db-dir",
    "posix_signals": "a POSIX host (Linux, macOS, or WSL)",
    "named_log_file": "--server-command with the {log} placeholder",
    "unprivileged_posix": "a POSIX host running as a non-root user",
}


@dataclass(frozen=True)
class SkipCondition:
    target: str
    name: str
    skip_when_present: bool

    @property
    def skip_reason(self) -> str:
        if self.skip_when_present:
            return f"Incompatible with {self.target}: {self.name}"
        return f"Requires {self.target}: {self.name}"


def parse_skip_condition(value: object) -> SkipCondition:
    """Parse the complete supported ``skip_if`` grammar or fail closed."""
    if not isinstance(value, str):
        raise ValueError("skip_if must be a string")
    match = _CONDITION_RE.fullmatch(value)
    if match is None:
        raise ValueError(f"unsupported or malformed skip_if condition: {value!r}")

    target = match.group("presence") or match.group("missing")
    skip_when_present = match.group("missing") is None and match.group("not") is None
    return SkipCondition(
        target=target,
        name=match.group("name"),
        skip_when_present=skip_when_present,
    )


def parse_skip_conditions(value: object) -> tuple[SkipCondition, ...]:
    """Parse one or more atomic conditions joined by the exact ``or`` operator."""
    if not isinstance(value, str):
        raise ValueError("skip_if must be a string")
    alternatives = value.split(" or ")
    if any(not alternative for alternative in alternatives):
        raise ValueError(f"unsupported or malformed skip_if condition: {value!r}")
    return tuple(parse_skip_condition(alternative) for alternative in alternatives)


def parse_min_version(value: object) -> tuple[int, int, int]:
    """Parse the closed ``major.minor.patch`` requirement format."""
    if not isinstance(value, str):
        raise ValueError("min_version must be a string in major.minor.patch form")
    match = _VERSION_RE.fullmatch(value)
    if match is None:
        raise ValueError("min_version must use major.minor.patch numeric form")
    return (
        int(match.group("major")),
        int(match.group("minor")),
        int(match.group("patch")),
    )


def config_skip_reason(key: str) -> str:
    return f"Requires config '{key}' (use {CONFIG_OPTION_MAP[key]})"


def keeps_database_across_restart(test: MooTestCase) -> bool:
    """Whether a ``restart_server`` step restarts on the database the server wrote."""
    return any(
        step.restart_server is not None and not step.restart_server.reset_db
        for step in [*test.steps, *test.cleanup]
    )


def declared_literal_skip_reason(suite: MooTestSuite, test: MooTestCase) -> str | None:
    """Return the one literal skip reason the canonical runner would emit."""
    if test.skip:
        return test.skip if isinstance(test.skip, str) else "Test marked as skip"
    if suite.skip:
        return suite.skip if isinstance(suite.skip, str) else "Suite marked as skip"
    return None


def declared_runtime_skip_reasons(suite: MooTestSuite, test: MooTestCase) -> set[str]:
    """Return exact runtime skip reasons authorized by YAML declarations."""
    literal_reason = declared_literal_skip_reason(suite, test)
    if literal_reason is not None:
        return {literal_reason}

    reasons: set[str] = set()
    if test.skip_if is not None:
        reasons.update(condition.skip_reason for condition in parse_skip_conditions(test.skip_if))
    for requires in (test.requires, suite.requires):
        reasons.update(f"Requires builtin: {name}" for name in requires.builtins)
        reasons.update(f"Requires feature: {name}" for name in requires.features)
    if suite.requires.min_version is not None:
        reasons.add(f"Requires server version >= {suite.requires.min_version}")
    reasons.update(config_skip_reason(key) for key in suite.requires.config)
    if any(step.restart_server is not None for step in [*test.steps, *test.cleanup]):
        reasons.add(config_skip_reason("managed_server"))
    return reasons
