"""Exercise profile authoring against the outbound option response shapes."""

import runpy
import sys
from pathlib import Path

import pytest
import yaml

from moo_conformance.moo_types import MooError
from moo_conformance.transport import ExecutionResult


@pytest.mark.parametrize(
    ("reported", "runtime_result", "want", "report_path"),
    [
        ("OBN_OFF", ExecutionResult(True, value="ON"), True, "/"),
        ("OBN_ON", ExecutionResult(True, value="OFF"), False, "/"),
        ("OBN_OFF", ExecutionResult(False, error=MooError.E_QUOTA), None, "/"),
        ("OBN_OFF", ExecutionResult(True, value="unexpected"), None, "/"),
        ("UNKNOWN", None, None, "."),
        ("OFF", None, False, "."),
        ("ON", ExecutionResult(True, value=0), False, "/"),
        ("OFF", ExecutionResult(True, value="probe"), True, "/"),
        ("ON", ExecutionResult(False, error=MooError.E_QUOTA), None, "/"),
    ],
)
def test_profile_outbound_probe(
    monkeypatch, capsys, reported, runtime_result, want, report_path
) -> None:
    calls: list[str] = []
    script = Path(__file__).resolve().parents[1] / "tools" / "probe_profile.py"
    monkeypatch.setattr(sys, "path", sys.path.copy())
    namespace = runpy.run_path(str(script))
    main = namespace["main"]

    class Transport:
        closed = False

        def __init__(self, host, port):
            assert (host, port) == ("localhost", 7777)

        def connect(self, user):
            assert user == "wizard"

        def disconnect(self):
            type(self).closed = True

        def execute(self, code):
            calls.append(code)
            if "OUTBOUND_NETWORK" in code:
                if f"options{report_path}OUTBOUND_NETWORK" in code:
                    return ExecutionResult(True, value=reported)
                return ExecutionResult(False, error=MooError.E_INVARG)
            if "open_network_connection()" in code or 'url_encode("probe")' in code:
                assert runtime_result is not None
                return runtime_result
            if "ONLY_32_BITS" in code:
                return ExecutionResult(True, value="#-1")
            if "server_version()" in code:
                return ExecutionResult(True, value="test version")
            if "function_info()" in code:
                return ExecutionResult(True, value=[])
            if "1 + 1.0" in code:
                return ExecutionResult(True, value=2.0)
            raise AssertionError(code)

    monkeypatch.setitem(main.__globals__, "SocketTransport", Transport)
    monkeypatch.setitem(main.__globals__, "vocabulary", lambda: {})
    monkeypatch.setattr(sys, "argv", [str(script), "--port", "7777", "--name", "test"])

    if want is None:
        reason = runtime_result.error.value if runtime_result and runtime_result.error else (
            "unexpected" if runtime_result else reported
        )
        with pytest.raises(RuntimeError, match=reason):
            main()
        assert capsys.readouterr().out == ""
    else:
        assert main() == 0
        assert yaml.safe_load(capsys.readouterr().out)["options"]["OUTBOUND_NETWORK"] is want
    assert Transport.closed
    probes = [
        code for code in calls
        if "open_network_connection()" in code or 'url_encode("probe")' in code
    ]
    assert len(probes) == (1 if runtime_result is not None else 0)
    if probes:
        builtin = "open_network_connection" if reported.startswith("OBN_") else "url_encode"
        assert builtin in probes[0]
