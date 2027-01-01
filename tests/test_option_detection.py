from moo_conformance.capability_probes import CapabilityProbes


class FailingTransport:
    def execute(self, _code: str):
        raise AssertionError("manifest-backed option detection must not probe the server")


def test_has_option_uses_validated_profile_feature_before_server_probe():
    probes = CapabilityProbes(FailingTransport())

    assert probes.has_option("PROMOTE_NUMBERS", {"option.PROMOTE_NUMBERS": True})
