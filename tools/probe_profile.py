"""Collect the evidence for an engine profile from a running server.

Connects as Wizard, records function_info() names, the profile options, and one
small probe per feature, and prints a draft profile. The probes are evidence for
the person writing profiles/<engine>.yaml; the harness never runs them.

    uv run python tools/probe_profile.py --port 7777 --name barn > draft.yaml
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from moo_conformance.admission import (  # noqa: E402
    CapabilityProbeError,
    CapabilityProbeFailure,
    resolve_outbound_network,
)
from moo_conformance.capability_probes import FEATURE_STATEMENTS  # noqa: E402
from moo_conformance.features import vocabulary  # noqa: E402
from moo_conformance.moo_literals import quote_moo_string  # noqa: E402
from moo_conformance.moo_types import MooError  # noqa: E402
from moo_conformance.transport import SocketTransport  # noqa: E402

# Each probe compiles and runs through eval(), so a parse error is a "no".
# The expression must return 1 when the feature is present.
PROBES = {
    "maps": "return typeof([1 -> 2]) == 10;",
    "waifs": "return typeof(WAIF) == 0 && WAIF == 13;",
    "anonymous": "return typeof(ANON) == 0 && ANON == 12;",
    "booleans": "return typeof(true) == 14;",
    "bitwise_operators": "return (6 &. 3) == 2;",
    "index_extensions": "return {7, 8}[^] == 7;",
    "for_key_value": "r = {}; for v, k in ({5}) r = {v, k}; endfor return r == {5, 1};",
    "multiple_inheritance": 'return `function_info("parents") ! ANY => 0\' != 0;',
    # Installs a temporary $str_proto with one verb, calls it on a string, removes it.
    "primitive_prototypes": (
        'o = create($nothing); add_verb(o, {player, "rxd", "probe"}, {"this", "none", "this"}); '
        'set_verb_code(o, "probe", {"return 1;"}); '
        'add_property(#0, "str_proto", o, {player, "r"}); '
        'r = `"abc":probe() ! ANY => 0\'; delete_property(#0, "str_proto"); recycle(o); return r;'
    ),
    "64bit": "return 2147483647 + 1 > 0;",
    "list_addition": "return {1} + {2} == {1, 2} && {1} + 2 == {1, 2};",
    "string_collections": (
        'r = ""; for c in ("ab") r = r + c; endfor return ("b" in "abc") == 2 && r == "ab";'
    ),
    "toast_errors": "return {typeof(E_FILE), typeof(E_EXEC), typeof(E_INTRPT)} == {3, 3, 3};",
    "misplaced_anchor_errors": (
        'return {`match("ab", "a$b") ! E_INVARG => 1\', '
        '`match("abc", "a^b") ! E_INVARG => 1\'} == {1, 1};'
    ),
    # The statement the harness probes at run time when no profile is given.
    "float_literals_read_back": FEATURE_STATEMENTS["float_literals_read_back"],
}


def run_probe(transport: SocketTransport, code: str) -> tuple[bool | None, object]:
    """Whether a probe answered 1 (None: it could not run), and its raw answer."""
    result = transport.execute(f"; r = eval({quote_moo_string(code)}); return r;")
    if not result.success:
        return None, f"{result.error}: {result.error_message}"
    value = result.value
    if isinstance(value, list) and len(value) == 2 and value[0] == 1:
        return value[1] == 1, value[1]
    return False, value


class _FlowRange(list[int]):
    """A [min, max] pair written on one line."""


yaml.SafeDumper.add_representer(
    _FlowRange, lambda d, v: d.represent_sequence("tag:yaml.org,2002:seq", v, flow_style=True)
)


def builtin_ranges(signatures: object) -> dict[str, list[int]]:
    """{name: [min args, max args]} from function_info() rows; max -1 means no limit."""
    if not isinstance(signatures, list):
        raise CapabilityProbeError(f"function_info() did not return a list: {signatures!r}")
    return {name: _FlowRange([low, high]) for name, low, high in sorted(signatures)}


def probe_outbound_network(transport: SocketTransport) -> tuple[object, bool]:
    for separator in (".", "/"):
        result = transport.execute(
            f'; return server_version("options{separator}OUTBOUND_NETWORK");'
        )
        if not result.success:
            if result.error == MooError.E_INVARG:
                continue
            detail = result.error_message or result.error or "unsuccessful execution"
            raise CapabilityProbeFailure(f"Failed to probe option OUTBOUND_NETWORK: {detail}")

        reported = result.value
        if separator == "/" and reported in ("ON", "OFF"):
            # Toast's slash-only version metadata gives its build default.
            # Its url_encode uses the runtime switch without opening a socket.
            result = transport.execute('; return `url_encode("probe") ! E_PERM => 0\';')
            if not result.success:
                detail = result.error_message or result.error or "unsuccessful execution"
                raise CapabilityProbeFailure(f"Failed to probe option OUTBOUND_NETWORK: {detail}")
            if result.value == "probe":
                return reported, True
            if type(result.value) is int and result.value == 0:
                return reported, False
            raise CapabilityProbeError(
                "Failed to probe option OUTBOUND_NETWORK: "
                f"unexpected runtime result {result.value!r}"
            )

        return reported, resolve_outbound_network(reported, transport.execute)

    raise CapabilityProbeError(
        "Failed to probe option OUTBOUND_NETWORK: "
        "neither supported server_version option path is available"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()

    transport = SocketTransport(args.host, args.port)
    transport.connect("wizard")
    try:
        version = transport.execute("; return server_version();").value
        signatures = transport.execute(
            "; r = {}; for f in (function_info()) r = {@r, {f[1], f[2], f[3]}}; endfor return r;"
        ).value
        outbound_setting, outbound = probe_outbound_network(transport)
        only_32_bits = None
        for separator in ("/", "."):
            result = transport.execute(
                f'; return server_version("options{separator}ONLY_32_BITS");'
            )
            if result.success:
                only_32_bits = result.value
                break
        promote = transport.execute("; return `1 + 1.0 ! ANY';")

        features: dict[str, bool | None] = {}
        evidence = {}
        for name in vocabulary():
            if name in PROBES:
                present, raw = run_probe(transport, PROBES[name])
                features[name] = bool(present)
                evidence[name] = f"{PROBES[name]} -> {raw!r}"
            else:
                features[name] = None
    finally:
        transport.disconnect()

    print(f"# probe of {args.name}: server_version() = {version!r}")
    print(f"# server_version option OUTBOUND_NETWORK: {outbound_setting!r}")
    print(f"# server_version option ONLY_32_BITS: {only_32_bits!r}")
    print(f"# 1 + 1.0 -> {promote.value if promote.success else promote.error!r}")
    print(f"# runtime option OUTBOUND_NETWORK: {outbound!r}")
    for name, line in evidence.items():
        print(f"# {name}: {line}")
    print("# features set to null have no probe; decide them from the engine's source or docs.")
    print(
        yaml.safe_dump(
            {
                "name": args.name,
                "description": "",
                "features": features,
                "options": {
                    "OUTBOUND_NETWORK": outbound,
                    "PROMOTE_NUMBERS": promote.success
                    and isinstance(promote.value, (int, float))
                    and not isinstance(promote.value, bool),
                    "ONLY_32_BITS": only_32_bits not in (None, "#-1", "OFF") and only_32_bits != [],
                },
                "builtins": builtin_ranges(signatures),
            },
            sort_keys=False,
            width=100,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
