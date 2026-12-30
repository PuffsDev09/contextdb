import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import pytest


@pytest.fixture(params=["module", "script"])
def command(request: pytest.FixtureRequest) -> list[str]:
    if request.param == "module":
        return [sys.executable, "-m", "contextdb"]

    script = "contextdb.exe" if sys.platform == "win32" else "contextdb"
    return [str(Path(sys.executable).with_name(script))]


def run_cli(command: list[str], cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*command, *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=10,
    )


@pytest.mark.parametrize("args", [(), ("--help",)])
def test_startup_and_help(command: list[str], tmp_path: Path, args: tuple[str, ...]) -> None:
    result = run_cli(command, tmp_path, *args)

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert "contextdb" in result.stdout
    assert "--help" in result.stdout
    assert "--version" in result.stdout


def test_version(command: list[str], tmp_path: Path) -> None:
    result = run_cli(command, tmp_path, "--version")

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout.strip() == f"contextdb {version('contextdb')}"


def test_invalid_argument(command: list[str], tmp_path: Path) -> None:
    result = run_cli(command, tmp_path, "--invalid")

    assert result.returncode == 2
    assert result.stdout == ""
    assert "--invalid" in result.stderr
