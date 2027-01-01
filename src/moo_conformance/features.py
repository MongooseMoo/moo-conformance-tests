"""Feature vocabulary and engine profiles.

Tests declare what they need (``requires.features`` and ``requires.builtins`` on a
suite or a test, plus ``skip_if``). A profile declares what one engine has. With
``--profile`` the harness runs exactly the tests whose declared needs the profile
meets; nothing is probed or inferred to make that choice.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from .conditions import parse_skip_conditions

if TYPE_CHECKING:
    from .schema import MooTestCase, MooTestSuite

_PACKAGE = Path(__file__).parent
PROFILES_DIR = _PACKAGE / "profiles"
PROFILE_OPTIONS = ("OUTBOUND_NETWORK", "PROMOTE_NUMBERS", "ONLY_32_BITS")
_PROFILE_FIELDS = frozenset({"name", "description", "engine", "features", "options", "builtins"})


@dataclass(frozen=True)
class Feature:
    name: str
    description: str
    annotate: bool


@cache
def vocabulary() -> dict[str, Feature]:
    """Every feature name a test may require, from features.yaml."""
    data = yaml.safe_load((_PACKAGE / "features.yaml").read_text(encoding="utf-8"))
    features = {}
    for name, entry in data.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("description"), str):
            raise ValueError(f"features.yaml: {name} needs a description")
        features[str(name)] = Feature(
            name=str(name),
            description=" ".join(entry["description"].split()),
            annotate=entry.get("annotate", True) is not False,
        )
    return features


def check_feature_names(names: list[str], context: str) -> None:
    unknown = sorted(set(names) - set(vocabulary()))
    if unknown:
        raise ValueError(
            f"{context} names features missing from features.yaml: {', '.join(unknown)}"
        )


def split_builtin(spec: str) -> tuple[str, int | None]:
    """``name`` or ``name/N`` (the builtin called with N arguments) as (name, N)."""
    name, _, count = spec.partition("/")
    return name, int(count) if count else None


def accepts(arg_range: tuple[int, int], count: int | None) -> bool:
    """Whether a function_info() [min, max] range (max -1: no limit) allows count args."""
    if count is None:
        return True
    low, high = arg_range
    return count >= low and (high == -1 or count <= high)


@dataclass(frozen=True)
class Profile:
    name: str
    description: str
    features: dict[str, bool]
    options: dict[str, bool]
    # Each registered builtin with its function_info() [min args, max args].
    builtins: dict[str, tuple[int, int]]

    def manifest_features(self) -> dict[str, object]:
        """The profile in the harness's existing ``feature.X``/``option.X`` form."""
        values: dict[str, object] = {f"feature.{k}": v for k, v in self.features.items()}
        values.update({f"option.{k}": v for k, v in self.options.items()})
        return values

    def has(self, kind: str, name: str) -> bool:
        if kind == "feature":
            return self.features[name]
        if kind == "option":
            if name not in self.options:
                raise ValueError(f"profile {self.name} does not declare option {name}")
            return self.options[name]
        builtin, count = split_builtin(name)
        return builtin in self.builtins and accepts(self.builtins[builtin], count)


def load_profile(name_or_path: str) -> Profile:
    """Load a packaged profile by name, or a profile file by path."""
    path = Path(name_or_path)
    if not path.is_file():
        path = PROFILES_DIR / f"{name_or_path}.yaml"
    if not path.is_file():
        known = sorted(p.stem for p in PROFILES_DIR.glob("*.yaml"))
        raise ValueError(f"unknown profile {name_or_path!r}; packaged profiles: {', '.join(known)}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: a profile must be a mapping")
    extra = sorted(set(data) - _PROFILE_FIELDS)
    if extra:
        raise ValueError(f"{path}: unknown profile fields: {', '.join(extra)}")

    features = data.get("features")
    if not isinstance(features, dict) or any(type(v) is not bool for v in features.values()):
        raise ValueError(f"{path}: features must map each feature name to true or false")
    vocab = set(vocabulary())
    missing = sorted(vocab - set(features))
    unknown = sorted(set(features) - vocab)
    if missing or unknown:
        raise ValueError(
            f"{path}: profile must declare every feature in features.yaml exactly; "
            f"missing={missing} unknown={unknown}"
        )

    options = data.get("options")
    if (
        not isinstance(options, dict)
        or set(options) != set(PROFILE_OPTIONS)
        or any(type(v) is not bool for v in options.values())
    ):
        raise ValueError(
            f"{path}: options must set each of {', '.join(PROFILE_OPTIONS)} to true or false"
        )

    builtins = data.get("builtins")
    if (
        not isinstance(builtins, dict)
        or not builtins
        or any(
            not isinstance(name, str)
            or not isinstance(arg_range, list)
            or len(arg_range) != 2
            or any(type(n) is not int for n in arg_range)
            for name, arg_range in builtins.items()
        )
    ):
        raise ValueError(
            f"{path}: builtins must map every builtin the engine registers to its "
            "function_info() [min args, max args]"
        )

    return Profile(
        name=str(data.get("name", path.stem)),
        description=str(data.get("description", "")),
        features=dict(features),
        options=dict(options),
        builtins={name: (low, high) for name, (low, high) in builtins.items()},
    )


def required_features(suite: MooTestSuite, test: MooTestCase) -> list[str]:
    names = [*suite.requires.features, *test.requires.features]
    return list(dict.fromkeys(names))


def unmet_requirements(profile: Profile, suite: MooTestSuite, test: MooTestCase) -> list[str]:
    """Each declared need of this test that the profile does not meet."""
    unmet = [
        f"feature.{name}"
        for name in required_features(suite, test)
        if not profile.has("feature", name)
    ]
    for name in dict.fromkeys([*suite.requires.builtins, *test.requires.builtins]):
        if not profile.has("builtin", name):
            unmet.append(f"builtin.{name}")
    if test.skip_if is not None:
        for condition in parse_skip_conditions(test.skip_if):
            if profile.has(condition.target, condition.name) == condition.skip_when_present:
                unmet.append(f"skip_if {condition.skip_reason}")
    return unmet
