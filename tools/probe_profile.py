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
from moo_conformance.features import vocabulary  # noqa: E402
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
        "return {`match(\"ab\", \"a$b\") ! E_INVARG => 1', "
        "`match(\"abc\", \"a^b\") ! E_INVARG => 1'} == {1, 1};"
    ),
    # The same statement the harness probes at run time (test_conformance._has_feature).
    "float_literals_read_back": "return tofloat(toliteral(1.0 / 3.0)) == 1.0 / 3.0;",
}


def run_probe(transport, code: str):
    literal = '"' + code.replace("\\", "\\\\").replace('"', '\\"') + '"'
    result = transport.execute(f"; r = eval({literal}); return r;")
    if not result.success:
        return None, f"{result.error}: {result.error_message}"
    value = result.value
    if isinstance(value, list) and len(value) == 2 and value[0] == 1:
        return value[1] == 1, value[1]
    return False, value


class _FlowRange(list):
    """A [min, max] pair written on one line."""


yaml.SafeDumper.add_representer(
    _FlowRange, lambda d, v: d.represent_sequence("tag:yaml.org,2002:seq", v, flow_style=True)
)


def builtin_ranges(signatures) -> dict[str, list[int]]:
    """{name: [min args, max args]} from function_info() rows; max -1 means no limit."""
    return {name: _FlowRange([low, high]) for name, low, high in sorted(signatures)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()

    transport = SocketTransport(args.host, args.port)
    transport.connect("wizard")
    version = transport.execute("; return server_version();").value
    signatures = transport.execute(
        "; r = {}; for f in (function_info()) r = {@r, {f[1], f[2], f[3]}}; endfor return r;"
    ).value
    options = {}
    for option in ("OUTBOUND_NETWORK", "ONLY_32_BITS"):
        value = None
        for key in (f"options/{option}", f"options.{option}"):
            result = transport.execute(f'; return server_version("{key}");')
            if result.success:
                value = result.value
                break
        options[option] = value
    promote = transport.execute("; return `1 + 1.0 ! ANY';")
    # Outbound connections as the server is running: server_version() reports only
    # the build setting (LambdaMOO's OBN_OFF is built in but off until +O). Port 1 on
    # localhost refuses; only a disabled open_network_connection() answers E_PERM.
    outbound = transport.execute(
        "; r = `open_network_connection(\"127.0.0.1\", 1) ! ANY'; "
        "typeof(r) == OBJ && boot_player(r); return r == E_PERM;"
    )

    features = {}
    evidence = {}
    for name in vocabulary():
        if name in PROBES:
            present, raw = run_probe(transport, PROBES[name])
            features[name] = bool(present)
            evidence[name] = f"{PROBES[name]} -> {raw!r}"
        else:
            features[name] = None
    transport.disconnect()

    print(f"# probe of {args.name}: server_version() = {version!r}")
    for option, value in options.items():
        print(f"# server_version option {option}: {value!r}")
    print(f"# 1 + 1.0 -> {promote.value if promote.success else promote.error!r}")
    print(
        '# open_network_connection("127.0.0.1", 1) == E_PERM -> '
        f"{outbound.value if outbound.success else outbound.error!r}"
    )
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
                    "OUTBOUND_NETWORK": outbound.success and outbound.value == 0,
                    "PROMOTE_NUMBERS": promote.success
                    and isinstance(promote.value, (int, float))
                    and not isinstance(promote.value, bool),
                    "ONLY_32_BITS": options["ONLY_32_BITS"] not in (None, "#-1", "OFF")
                    and options["ONLY_32_BITS"] != [],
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
