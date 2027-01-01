"""The harness, the tools and the benchmarks pass mypy's strict checks."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_configured_files_pass_strict_mypy(platform: str, tmp_path: Path) -> None:
    # pyproject.toml names the files and sets strict. Each platform keeps its own
    # cache, because code behind a sys.platform check is analyzed on only one.
    command = [sys.executable, "-m", "mypy", "--platform", platform, "--cache-dir", str(tmp_path)]
    result = subprocess.run(
        command, cwd=Path(__file__).parents[1], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stdout + result.stderr
