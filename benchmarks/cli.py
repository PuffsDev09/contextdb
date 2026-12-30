"""Medianas locales. Ejecutar con el entorno editable: python benchmarks/cli.py."""

import json
import os
import platform
import sqlite3
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from importlib.metadata import version
from io import StringIO
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from contextdb.interfaces.cli.main import main

QUERIES = (
    ("--version",), ("--help",), ("project", "list"), ("memory", "list", "tienda"),
    ("memory", "show", "tienda", "--memory-id", "m-000"),
)


def external(program: Path, root: Path, args: tuple[str, ...]) -> float:
    start = perf_counter()
    outcome = subprocess.run(
        [program, *args], cwd=root, input=b"", capture_output=True, check=True, timeout=30
    )
    elapsed = perf_counter() - start
    assert outcome.stdout and not outcome.stderr, outcome
    return elapsed * 1000


def internal(args: tuple[str, ...]) -> float:
    with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
        start = perf_counter()
        response = main(args)
        elapsed = perf_counter() - start
        assert response == 0 and out.getvalue() and not err.getvalue(), (args, err.getvalue())
        return elapsed * 1000


def measure(root: Path) -> None:
    for variable in tuple(os.environ):
        if variable.startswith("CONTEXTDB_"):
            del os.environ[variable]
    os.environ["CONTEXTDB_HOME"] = str(root / "perfil temporal")
    program = Path(sys.executable).with_name("contextdb.exe" if os.name == "nt" else "contextdb")
    start = perf_counter()
    internal(("init",))
    internal(("project", "create", "tienda"))
    for i in range(30):
        internal((
            "memory", "add", "tienda", "--memory-id", f"m-{i:03}", "--event-id", f"e-{i}",
            "--content", f"Tarea ficticia número {i}", "--kind", "task", "--status", "active",
            "--at", "2026-12-30T16:00:00Z",
        ))
    preparation = perf_counter() - start
    with redirect_stdout(StringIO()) as report:
        assert main(["index", "status", "--json"]) == 0
    assert json.loads(report.getvalue())["data"]["memories"] == 30
    print(platform.platform(), sys.version.split()[0], sqlite3.sqlite_version, version("contextdb"))
    print(f"Preparation: {preparation:.3f} s. Medians of 7 runs (ms).", flush=True)
    for args in QUERIES:
        external(program, root, args)
        internal(args)
        wall = [external(program, root, args) for _ in range(7)]
        warm = [internal(args) for _ in range(7)]
        print(f"{' '.join(args)}: process={median(wall):.3f} in_process={median(warm):.3f}", flush=True)


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        measure(Path(directory))
