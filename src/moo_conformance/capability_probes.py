"""What one running server can do, found by asking it."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from .admission import CapabilityProbeError, CapabilityProbeFailure, resolve_outbound_network
from .conditions import SkipCondition
from .features import accepts, split_builtin
from .moo_literals import quote_moo_string
from .moo_types import MooError
from .schema import force_statement_mode
from .transport import ExecutionResult, MooTransport

# The capabilities a profile or comparison manifest declares, by "feature.X",
# "option.X" and "runtime.X" keys. A declared value is used without a probe.
ProfileFeatures = Mapping[str, object]

# Feature names resolved through server_version("features") before the
# vocabulary existed; the engines' CI manifests and servers report these.
_SERVER_VERSION_FEATURES = frozenset(
    {
        "fork",
        "forking",
        "tasks",
        "exec_support",
        "command_dispatch",
        "server_options",
        "toastcore_fixture",
        "anonymous",
        "index_extensions",
    }
)

# Statements that return 1 when the server has a feature it does not advertise.
FEATURE_STATEMENTS = {
    "maps": 'return eval("return [1 -> 2];")[1];',
    # The engine's choice, visible at run time: 15 digits of 1/3 read back as a
    # different double.
    "float_literals_read_back": "return tofloat(toliteral(1.0 / 3.0)) == 1.0 / 3.0;",
    "connectable_listener_port": """
        available = listeners();
        if (length(available) == 0)
          return 0;
        endif
        port = available[1]["port"];
        conn = open_network_connection("localhost", port);
        boot_player(conn);
        return 1;
    """,
    "ephemeral_listen": """
        port = listen(player, 0, ["print-messages" -> 1]);
        unlisten(0);
        return 1;
    """,
}


class CapabilityProbes:
    """Asks one server about its capabilities and remembers the answers.

    Every probe runs as the wizard. A probe that fails, or answers with
    something unexpected, raises CapabilityProbeError and is not remembered.
    """

    def __init__(self, transport: MooTransport) -> None:
        self._transport = transport
        self.reset()

    def reset(self) -> None:
        """Forget every answer."""
        self._builtins: dict[str, bool] = {}
        self._features: dict[str, bool] = {}
        self._options: dict[str, bool] = {}
        self._advertised: frozenset[str] | None = None
        self._version: tuple[int, int, int] | None = None

    def has(self, condition: SkipCondition, declared: ProfileFeatures | None = None) -> bool:
        """Whether the server has what a ``skip_if`` condition names."""
        if condition.target == "feature":
            return self.has_feature(condition.name, declared)
        if condition.target == "builtin":
            return self.has_builtin(condition.name)
        return self.has_option(condition.name, declared)

    def has_builtin(self, builtin: str) -> bool:
        """Whether the server registers a builtin; ``name/N``: and accepts N arguments."""
        if builtin not in self._builtins:
            name, count = split_builtin(builtin)
            capability = f"builtin {name} via function_info()"
            result = self._execute(capability, f"return function_info({quote_moo_string(name)});")
            if result.success:
                self._builtins[builtin] = count is None or accepts(
                    _argument_range(capability, result.value), count
                )
            elif result.error == MooError.E_INVARG:
                self._builtins[builtin] = False
            else:
                raise _rejected(capability, result)
        return self._builtins[builtin]

    def has_feature(self, feature: str, declared: ProfileFeatures | None = None) -> bool:
        declared = declared or {}
        if feature == "64bit":
            return self._is_64bit(declared)
        if f"feature.{feature}" in declared:
            return _declared_boolean("feature", feature, declared)
        if feature == "connectable_listener_port" and not self.has_option(
            "OUTBOUND_NETWORK", declared
        ):
            return False
        if feature in FEATURE_STATEMENTS:
            return self._run_feature_statement(feature)
        if feature in _SERVER_VERSION_FEATURES:
            return feature in self._advertised_features()
        # Features added with the feature vocabulary are decided only by a profile
        # (--profile or a manifest). Without one, the whole suite runs, as before.
        return True

    def has_option(self, option: str, declared: ProfileFeatures | None = None) -> bool:
        """Whether the server was built with an option switched on."""
        if declared is not None and f"option.{option}" in declared:
            return _declared_boolean("option", option, declared)
        if option not in self._options:
            self._options[option] = (
                self._promotes_numbers()
                if option == "PROMOTE_NUMBERS"
                else self._reported_option(option)
            )
        return self._options[option]

    def server_version(self) -> tuple[int, int, int]:
        if self._version is None:
            result = self._query("server version", "return server_version();")
            if not isinstance(result, str):
                raise CapabilityProbeError(
                    f"Failed to probe server version: expected a string, got {result!r}"
                )
            match = re.match(r"(\d+)\.(\d+)\.(\d+)(?:\D|$)", result)
            if match is None:
                raise CapabilityProbeError(
                    f"Failed to probe server version: unrecognized value {result!r}"
                )
            self._version = (int(match[1]), int(match[2]), int(match[3]))
        return self._version

    def _is_64bit(self, declared: ProfileFeatures) -> bool:
        """Resolve the word size from every declared fact about it, which must agree."""
        recorded: list[bool] = []
        if "feature.64bit" in declared:
            recorded.append(_declared_boolean("feature", "64bit", declared))
        if "runtime.arch_bits" in declared:
            arch_bits = declared["runtime.arch_bits"]
            if type(arch_bits) is not int or arch_bits not in (32, 64):
                raise CapabilityProbeError(
                    "Failed to probe feature 64bit: runtime.arch_bits must be "
                    f"32 or 64, got {arch_bits!r}"
                )
            recorded.append(arch_bits == 64)
        if "option.ONLY_32_BITS" in declared or not recorded:
            recorded.append(not self.has_option("ONLY_32_BITS", declared))
        if len(set(recorded)) > 1:
            raise CapabilityProbeError(
                "Failed to probe feature 64bit: conflicting architecture profile values"
            )
        return recorded[0]

    def _run_feature_statement(self, feature: str) -> bool:
        if feature not in self._features:
            # Database eval verbs may assume expression mode unless the program
            # begins with a statement marker. The transport supplies the eval
            # shortcut semicolon; this second one is part of the payload.
            code = force_statement_mode(FEATURE_STATEMENTS[feature])
            result = self._query(f"feature {feature}", code)
            if type(result) is not int or result not in (0, 1):
                raise CapabilityProbeError(
                    f"Failed to probe feature {feature}: expected 0 or 1, got {result!r}"
                )
            self._features[feature] = result == 1
        return self._features[feature]

    def _advertised_features(self) -> frozenset[str]:
        if self._advertised is None:
            result = self._query("server features", 'return server_version("features");')
            names = result if isinstance(result, list) else [None]
            features = frozenset(name for name in names if isinstance(name, str))
            if any(not isinstance(name, str) for name in names):
                raise CapabilityProbeError(
                    f"Failed to probe server features: expected a list of strings, got {result!r}"
                )
            self._advertised = features
        return self._advertised

    def _promotes_numbers(self) -> bool:
        option = "option PROMOTE_NUMBERS"
        result = self._query(f"{option} via numeric equality semantics", "return 1 == 1.0;")
        if type(result) is not int or result not in (0, 1):
            raise CapabilityProbeError(
                f"Failed to probe {option}: expected semantic result 0 or 1, got {result!r}"
            )
        return result == 1

    def _reported_option(self, option: str) -> bool:
        """Read an option by either of the names engines give it in server_version()."""
        capability = f"option {option}"
        for key in (f"options.{option}", f"options/{option}"):
            result = self._execute(capability, f"return server_version({quote_moo_string(key)});")
            if not result.success:
                if result.error == MooError.E_INVARG:
                    continue
                raise _rejected(capability, result)
            if option == "OUTBOUND_NETWORK":
                return resolve_outbound_network(
                    result.value, lambda code: self._execute(capability, code)
                )
            if result.value == "ON":
                return True
            if result.value in ("OFF", "#-1"):
                return False
            raise CapabilityProbeError(
                f"Failed to probe {capability}: expected ON, OFF, or #-1, got {result.value!r}"
            )
        raise CapabilityProbeError(
            f"Failed to probe {capability}: neither supported server_version "
            "option path is available"
        )

    def _query(self, capability: str, code: str) -> object:
        """The value of a probe that must succeed."""
        result = self._execute(capability, code)
        if not result.success:
            raise _rejected(capability, result)
        return result.value

    def _execute(self, capability: str, code: str) -> ExecutionResult:
        try:
            self._transport.switch_user("wizard")
            return self._transport.execute(code)
        except CapabilityProbeError:
            raise
        except Exception as exc:
            raise CapabilityProbeError(f"Failed to probe {capability}: {exc}") from exc


@dataclass
class RestartEngine:
    """Capability-probe target for the --restart-server-command engine."""

    transport: MooTransport
    profile_features: ProfileFeatures
    named_log_file: str | None
    probes: CapabilityProbes = field(init=False)

    def __post_init__(self) -> None:
        self.probes = CapabilityProbes(self.transport)


def _rejected(capability: str, result: ExecutionResult) -> CapabilityProbeFailure:
    detail = result.error_message or result.error or "unsuccessful execution"
    return CapabilityProbeFailure(f"Failed to probe {capability}: {detail}")


def _declared_boolean(kind: str, name: str, declared: ProfileFeatures) -> bool:
    value = declared[f"{kind}.{name}"]
    if not isinstance(value, bool):
        raise CapabilityProbeError(
            f"Failed to probe {kind} {name}: profile value must be boolean, got {value!r}"
        )
    return value


def _argument_range(capability: str, info: object) -> tuple[int, int]:
    """The argument counts in function_info()'s {name, min args, max args, types}."""
    if isinstance(info, list) and len(info) >= 3:
        low, high = info[1:3]
        if isinstance(low, int) and isinstance(high, int):
            return low, high
    raise CapabilityProbeError(
        f"Failed to probe {capability}: expected {{name, min, max, types}}, got {info!r}"
    )
