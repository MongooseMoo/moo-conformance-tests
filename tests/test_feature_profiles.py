"""Feature vocabulary, test-level requires, and --profile selection."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from moo_conformance import plugin
from moo_conformance.features import (
    PROFILES_DIR,
    load_profile,
    unmet_requirements,
    vocabulary,
)
from moo_conformance.schema import validate_test_suite

pytest_plugins = ("pytester",)


def _suite(**extra):
    return validate_test_suite({"name": "s", "tests": [{"name": "t", "code": "1"}], **extra})


def _profile_file(tmp_path: Path, **overrides) -> Path:
    data = {
        "name": "tiny",
        "features": {name: False for name in vocabulary()},
        "options": {"OUTBOUND_NETWORK": False, "PROMOTE_NUMBERS": False, "ONLY_32_BITS": True},
        "builtins": {"length": [1, 1], "notify": [2, 3], "tostr": [0, -1]},
    }
    for key, value in overrides.items():
        if key == "features":
            data["features"].update(value)
        else:
            data[key] = value
    path = tmp_path / "tiny.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_unknown_suite_feature_is_rejected() -> None:
    with pytest.raises(ValueError, match="missing from features.yaml: mapz"):
        _suite(requires={"features": ["mapz"]})


def test_unknown_skip_if_feature_is_rejected() -> None:
    with pytest.raises(ValueError, match="missing from features.yaml: mapz"):
        validate_test_suite(
            {"name": "s", "tests": [{"name": "t", "code": "1", "skip_if": "feature.mapz"}]}
        )


def test_test_level_requires_parses_features_and_builtins() -> None:
    suite = validate_test_suite(
        {
            "name": "s",
            "tests": [
                {
                    "name": "t",
                    "code": "1",
                    "requires": {"features": ["maps"], "builtins": ["mapkeys"]},
                }
            ],
        }
    )
    assert suite.tests[0].requires.features == ["maps"]
    assert suite.tests[0].requires.builtins == ["mapkeys"]


def test_test_level_requires_rejects_suite_only_fields() -> None:
    with pytest.raises(ValueError, match="Unknown field"):
        validate_test_suite(
            {
                "name": "s",
                "tests": [{"name": "t", "code": "1", "requires": {"config": ["server_dir"]}}],
            }
        )


def test_every_packaged_profile_loads() -> None:
    names = [path.stem for path in PROFILES_DIR.glob("*.yaml")]
    assert "toaststunt" in names
    for name in names:
        assert load_profile(name).name == name


def test_profile_must_declare_every_feature(tmp_path: Path) -> None:
    path = _profile_file(tmp_path)
    data = yaml.safe_load(path.read_text())
    del data["features"]["maps"]
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match="missing=\\['maps'\\]"):
        load_profile(str(path))


def test_unmet_requirements_lists_each_missing_need(tmp_path: Path) -> None:
    profile = load_profile(str(_profile_file(tmp_path, features={"waifs": True})))
    suite = validate_test_suite(
        {
            "name": "s",
            "requires": {"features": ["maps"], "builtins": ["length"]},
            "tests": [
                {
                    "name": "t",
                    "code": "1",
                    "skip_if": "not feature.64bit",
                    "requires": {"features": ["waifs"], "builtins": ["mapkeys"]},
                }
            ],
        }
    )
    assert unmet_requirements(profile, suite, suite.tests[0]) == [
        "feature.maps",
        "builtin.mapkeys",
        "skip_if Requires feature: 64bit",
    ]


def test_builtin_argument_count_is_checked_against_profile_range(tmp_path: Path) -> None:
    profile = load_profile(str(_profile_file(tmp_path)))
    suite = validate_test_suite(
        {
            "name": "s",
            "tests": [
                {"name": name, "code": "1", "requires": {"builtins": [spec]}}
                for name, spec in [
                    ("within", "notify/3"),
                    ("above", "notify/4"),
                    ("below", "notify/1"),
                    ("unlimited", "tostr/9"),
                    ("absent", "mapkeys/1"),
                ]
            ],
        }
    )
    unmet = {t.name: unmet_requirements(profile, suite, t) for t in suite.tests}
    assert unmet == {
        "within": [],
        "above": ["builtin.notify/4"],
        "below": ["builtin.notify/1"],
        "unlimited": [],
        "absent": ["builtin.mapkeys/1"],
    }


def test_profile_builtins_must_carry_argument_ranges(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="min args, max args"):
        load_profile(str(_profile_file(tmp_path, builtins=["length"])))


def test_builtin_requirement_rejects_malformed_argument_count() -> None:
    with pytest.raises(ValueError, match="non-empty names"):
        _suite(requires={"builtins": ["notify/x"]})


def test_profile_option_drives_skip_if(tmp_path: Path) -> None:
    profile = load_profile(str(_profile_file(tmp_path)))
    suite = validate_test_suite(
        {
            "name": "s",
            "tests": [
                {"name": "off", "code": "1", "skip_if": "option.OUTBOUND_NETWORK"},
                {"name": "on", "code": "1", "skip_if": "not option.OUTBOUND_NETWORK"},
            ],
        }
    )
    assert unmet_requirements(profile, suite, suite.tests[0]) == []
    assert unmet_requirements(profile, suite, suite.tests[1]) == [
        "skip_if Requires option: OUTBOUND_NETWORK"
    ]


def test_profile_deselects_unmet_tests_at_collection(pytester, tmp_path: Path) -> None:
    suites = pytester.path / "suites"
    suites.mkdir()
    (suites / "mixed.yaml").write_text(
        """name: mixed
tests:
  - name: plain
    code: "1"
  - name: needs_maps
    code: "1"
    requires: {features: [maps]}
""",
        encoding="utf-8",
    )
    profile = _profile_file(tmp_path)
    pytester.makeconftest(
        "\n".join(
            [
                "from pathlib import Path",
                "from moo_conformance import plugin",
                f"plugin.get_tests_dir = lambda: Path({str(suites)!r})",
            ]
        )
    )
    pytester.makepyfile(
        """
        def test_case(yaml_test_case):
            pass
        """
    )
    original = plugin.get_tests_dir
    try:
        result = pytester.runpytest("-q", f"--profile={profile}", "-p", "no:cacheprovider")
    finally:
        plugin.get_tests_dir = original
    result.assert_outcomes(passed=1, deselected=1)
    result.stdout.fnmatch_lines(["*feature.maps*1 tests*"])


def test_table_row_requires_applies_only_to_cases_from_that_row() -> None:
    suite = validate_test_suite(
        {
            "name": "s",
            "tests": [
                {
                    "name": "shape_{kind}",
                    "code": "typeof({expr})",
                    "requires": {"builtins": ["typeof"]},
                    "table": {
                        "columns": ["kind", "expr"],
                        "rows": [
                            ["int", "1"],
                            [
                                "map",
                                "[1 -> 2]",
                                {"requires": {"features": ["maps"], "builtins": ["mapkeys"]}},
                            ],
                        ],
                    },
                }
            ],
        }
    )
    by_name = {t.name: t for t in suite.tests}
    assert by_name["shape_int"].requires.features == []
    assert by_name["shape_map"].requires.features == ["maps"]
    assert by_name["shape_map"].requires.builtins == ["typeof", "mapkeys"]
    assert by_name["shape_int"].requires.builtins == ["typeof"]
    assert by_name["shape_map"].code == "typeof([1 -> 2])"


def test_product_table_unions_axis_row_requires() -> None:
    suite = validate_test_suite(
        {
            "name": "s",
            "tests": [
                {
                    "name": "pair_{a}_{b}",
                    "code": "{{{a_expr}, {b_expr}}}",
                    "requires": {"features": ["booleans"]},
                    "table": {
                        "product": [
                            {
                                "columns": ["a", "a_expr"],
                                "rows": [
                                    ["i", "1"],
                                    ["m", "[]", {"requires": {"features": ["maps"]}}],
                                ],
                            },
                            {
                                "rows": [
                                    {"b": "w", "b_expr": "W", "requires": {"features": ["waifs"]}},
                                    {"b": "o", "b_expr": "#0"},
                                ]
                            },
                        ]
                    },
                }
            ],
        }
    )
    features = {t.name: t.requires.features for t in suite.tests}
    assert features == {
        "pair_i_w": ["booleans", "waifs"],
        "pair_i_o": ["booleans"],
        "pair_m_w": ["booleans", "maps", "waifs"],
        "pair_m_o": ["booleans", "maps"],
    }


def test_table_row_requires_rejects_unknown_feature() -> None:
    with pytest.raises(ValueError, match="missing from features.yaml: mapz"):
        validate_test_suite(
            {
                "name": "s",
                "tests": [
                    {
                        "name": "t_{k}",
                        "code": "1",
                        "table": {
                            "columns": ["k"],
                            "rows": [["x", {"requires": {"features": ["mapz"]}}]],
                        },
                    }
                ],
            }
        )
