import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from contextdb.interfaces.cli.main import main


class Terminal:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.home = root / "perfil de prueba"
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("CONTEXTDB_", "PYTHON"))}
        self.env.update(
            CONTEXTDB_HOME=str(self.home), LOCALAPPDATA=str(root / "datos-locales"),
            XDG_CONFIG_HOME=str(root / "config"), PYTHONUTF8="1", PYTHONNOUSERSITE="1",
            PIP_NO_INDEX="1", HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
        )

    def run(
        self, *args: str, code: int = 0, script: bool = False
    ) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, "-m", "contextdb"]
        if script:
            executable = "contextdb.exe" if sys.platform == "win32" else "contextdb"
            command = [str(Path(sys.executable).with_name(executable))]
        result = subprocess.run(
            [*command, *args], cwd=self.root, env=self.env, input="", capture_output=True,
            encoding="utf-8", timeout=30,
        )
        assert result.returncode == code, (args, result.stdout, result.stderr)
        assert "Traceback" not in result.stdout + result.stderr
        return result

    def __call__(self, *args: str, code: int = 0, script: bool = False) -> dict[str, Any]:
        process = self.run("--json", *args, code=code, script=script)
        assert process.stderr == ""
        result = json.loads(process.stdout)
        assert result["exit_code"] == code
        assert result["ok"] == (code in (0, 8))
        return result


@pytest.fixture
def cli(tmp_path: Path) -> Terminal:
    return Terminal(tmp_path)


@pytest.fixture
def initialized(cli: Terminal) -> Terminal:
    cli("init")
    cli("project", "create", "tienda", "--name", "Tienda ficticia")
    return cli
