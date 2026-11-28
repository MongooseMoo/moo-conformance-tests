import json
import subprocess
from pathlib import Path

import pytest

from moo_conformance.change_boundary import (
    ChangeBoundaryError,
    classify_candidate_change,
    classify_changed_paths,
    main,
)


def test_controller_only_change_is_admitted() -> None:
    result = classify_changed_paths(
        {
            ".github/workflows/toast-conformance.yml",
            "bench/run_bench.sh",
            "src/moo_conformance/_exec_fixtures/echo",
            "src/moo_conformance/runner.py",
            "tests/test_runner.py",
            "pyproject.toml",
            "uv.lock",
        }
    )

    assert result.mode == "controller"
    assert result.data_paths == ()
    assert result.neutral_paths == ()


def test_data_only_change_is_admitted() -> None:
    result = classify_changed_paths(
        {
            "ci/duplicate-baseline.json",
            "src/moo_conformance/_db/Test.db",
            "src/moo_conformance/_db/startup/startup-fixtures.sha256",
            "src/moo_conformance/_tests/basic/arithmetic.yaml",
        }
    )

    assert result.mode == "data"
    assert result.controller_paths == ()
    assert result.neutral_paths == ()


def test_feature_vocabulary_profiles_and_tools_are_controller() -> None:
    result = classify_changed_paths(
        {
            "src/moo_conformance/features.yaml",
            "src/moo_conformance/profiles/toaststunt.yaml",
            "tools/apply_features.py",
            "tools/table_labels/labels-a-00.jsonl",
        }
    )

    assert result.mode == "controller"
    assert result.data_paths == ()


def test_non_yaml_profile_path_fails_closed() -> None:
    with pytest.raises(ChangeBoundaryError, match="unclassified semantic paths"):
        classify_changed_paths({"src/moo_conformance/profiles/toaststunt.json"})


def test_neutral_only_change_is_admitted() -> None:
    result = classify_changed_paths({"LICENSE", "README.md", "docs/design.md"})

    assert result.mode == "neutral"
    assert result.neutral_paths == ("LICENSE", "README.md", "docs/design.md")


def test_python_under_packaged_test_tree_is_controller_code() -> None:
    result = classify_changed_paths({"src/moo_conformance/_tests/command/__init__.py"})

    assert result.mode == "controller"


def test_mixed_controller_and_data_change_fails_closed() -> None:
    with pytest.raises(ChangeBoundaryError, match="mixes controller and data changes"):
        classify_changed_paths(
            {
                "src/moo_conformance/schema.py",
                "src/moo_conformance/_tests/features/steps_basic.yaml",
            }
        )


def test_executable_fixture_mixed_with_test_data_fails_closed() -> None:
    with pytest.raises(ChangeBoundaryError, match="mixes controller and data changes"):
        classify_changed_paths(
            {
                "src/moo_conformance/_exec_fixtures/echo",
                "src/moo_conformance/_tests/features/steps_basic.yaml",
            }
        )


@pytest.mark.parametrize(
    "path",
    [
        "ci/unclassified.json",
        "scripts/generate.py",
        "src/another_package/runtime.py",
        "src/moo_conformance/schema.json",
        "src/moo_conformance/_tests/basic/unexpected.txt",
        "src/moo_conformance/_db/startup/fixture.bin",
        "unexpected.txt",
    ],
)
def test_unknown_semantic_path_fails_closed(path: str) -> None:
    with pytest.raises(ChangeBoundaryError, match="unclassified semantic paths"):
        classify_changed_paths({path})


def test_duplicate_and_noncanonical_paths_fail_closed() -> None:
    with pytest.raises(ChangeBoundaryError, match="canonical repository-relative POSIX path"):
        classify_changed_paths({"src/moo_conformance/../runner.py"})
    with pytest.raises(ChangeBoundaryError, match="canonical repository-relative POSIX path"):
        classify_changed_paths({"tests\\test_runner.py"})


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def _tracked_repo(root: Path, files: dict[str, str]) -> Path:
    root.mkdir()
    _git(root, "init", "--quiet")
    for relative, contents in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    _git(root, "add", "--all")
    return root


def test_candidate_change_compares_exact_tracked_git_trees(tmp_path: Path) -> None:
    trusted = _tracked_repo(
        tmp_path / "trusted",
        {
            "README.md": "same\n",
            "src/moo_conformance/runner.py": "old\n",
            "src/moo_conformance/_tests/basic/value.yaml": "same\n",
        },
    )
    candidate = _tracked_repo(
        tmp_path / "candidate",
        {
            "README.md": "same\n",
            "src/moo_conformance/runner.py": "new\n",
            "src/moo_conformance/_tests/basic/value.yaml": "same\n",
        },
    )

    result = classify_candidate_change(trusted, candidate)

    assert result.mode == "controller"
    assert result.changed_paths == ("src/moo_conformance/runner.py",)


def test_candidate_change_requires_repository_top_level(tmp_path: Path) -> None:
    trusted = _tracked_repo(
        tmp_path / "trusted",
        {"src/moo_conformance/runner.py": "old\n"},
    )
    candidate = _tracked_repo(
        tmp_path / "candidate",
        {"src/moo_conformance/runner.py": "new\n"},
    )

    with pytest.raises(
        ChangeBoundaryError,
        match="tracked-tree root must be the repository top-level",
    ):
        classify_candidate_change(trusted / "src", candidate)


@pytest.mark.parametrize("mode", ["100755", "120000"])
def test_candidate_change_rejects_non_regular_index_modes(
    tmp_path: Path,
    mode: str,
) -> None:
    trusted = _tracked_repo(tmp_path / "trusted", {"README.md": "same\n"})
    candidate = _tracked_repo(tmp_path / "candidate", {"README.md": "same\n"})
    object_id = _git(candidate, "rev-parse", ":README.md").strip()
    _git(
        candidate,
        "update-index",
        "--add",
        "--cacheinfo",
        f"{mode},{object_id},unsafe-entry",
    )

    with pytest.raises(
        ChangeBoundaryError,
        match=rf"unsupported git index mode.*unsafe-entry: {mode}",
    ):
        classify_candidate_change(trusted, candidate)


_TOASTCORE_GITLINK = "src/moo_conformance/_db/startup/toastcore"
_TOASTCORE_COMMIT = "1887eacd591d97fdc55d258a76e2167899b1951d"


def _add_gitlink(repo: Path, path: str) -> None:
    _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{_TOASTCORE_COMMIT},{path}")


def test_toastcore_gitlink_is_admitted_as_data(tmp_path: Path) -> None:
    trusted = _tracked_repo(tmp_path / "trusted", {"README.md": "same\n"})
    candidate = _tracked_repo(tmp_path / "candidate", {"README.md": "same\n"})
    _add_gitlink(candidate, _TOASTCORE_GITLINK)

    result = classify_candidate_change(trusted, candidate)

    assert result.mode == "data"
    assert result.data_paths == (_TOASTCORE_GITLINK,)


@pytest.mark.parametrize(
    "path",
    [
        "src/moo_conformance/_db/startup/other",
        "src/moo_conformance/_db/toastcore",
        "toastcore",
    ],
)
def test_other_gitlinks_are_rejected(tmp_path: Path, path: str) -> None:
    trusted = _tracked_repo(tmp_path / "trusted", {"README.md": "same\n"})
    candidate = _tracked_repo(tmp_path / "candidate", {"README.md": "same\n"})
    _add_gitlink(candidate, path)

    with pytest.raises(
        ChangeBoundaryError,
        match=rf"unsupported git index mode.*{path}: 160000",
    ):
        classify_candidate_change(trusted, candidate)


def test_gitmodules_is_controller() -> None:
    result = classify_changed_paths({".gitmodules"})

    assert result.mode == "controller"


def test_cli_writes_canonical_evidence(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    trusted = _tracked_repo(tmp_path / "trusted", {"README.md": "old\n"})
    candidate = _tracked_repo(tmp_path / "candidate", {"README.md": "new\n"})
    output = tmp_path / "boundary.json"

    assert (
        main(
            [
                "--trusted-root",
                str(trusted),
                "--candidate-root",
                str(candidate),
                "--output",
                str(output),
            ]
        )
        == 0
    )

    assert json.loads(output.read_text(encoding="utf-8")) == {
        "changed_paths": ["README.md"],
        "controller_paths": [],
        "data_paths": [],
        "mode": "neutral",
        "neutral_paths": ["README.md"],
        "schema_version": 1,
    }
    assert "change boundary: neutral" in capsys.readouterr().out
