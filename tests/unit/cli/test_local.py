import os
import tomllib
from argparse import Namespace
from pathlib import Path

import pytest

from contextdb.config.local import ConfigError, initialize, load_settings
from contextdb.interfaces.cli.parser import HelpRequested, UsageError, parse


def test_defaults_are_local(tmp_path: Path) -> None:
    settings = load_settings({}, {"LOCALAPPDATA": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path)})
    assert settings.home == tmp_path / ("ContextDB" if os.name == "nt" else "contextdb")
    assert not settings.home.exists()


def test_precedence_and_toml(tmp_path: Path) -> None:
    home = tmp_path / "Perfil á"
    config = load_settings({
        "home": str(home), "memory_root": str(tmp_path / "Memorias de ficción"),
        "exchange_root": str(tmp_path / "Intercambio"), "output": "json",
    }, {})
    assert initialize(config)
    original = config.file.read_bytes()
    assert set(tomllib.loads(original.decode("utf-8"))) == {
        "schema_version", "memory_root", "exchange_root", "sqlite_path", "output"
    }
    env = {"CONTEXTDB_HOME": str(home)}
    assert load_settings({}, env) == config
    env.update(CONTEXTDB_MEMORY_ROOT=str(tmp_path / "env"), CONTEXTDB_OUTPUT="text")
    assert load_settings({}, env).memory_root == tmp_path / "env"
    chosen = load_settings({"memory_root": str(tmp_path / "flag"), "output": "json"}, env)
    assert chosen.memory_root == tmp_path / "flag"
    assert chosen.output == "json"
    assert chosen.exchange_root == config.exchange_root
    assert config.file.read_bytes() == original
    assert not initialize(config)


@pytest.mark.parametrize("key,value", [
    ("memory_root", ".."), ("memory_root", ""), ("sqlite_path", "datos.json"),
    ("output", "xml"), ("exchange_root", "../salida"),
])
def test_invalid_settings(tmp_path: Path, key: str, value: str) -> None:
    with pytest.raises(ConfigError):
        load_settings({"home": str(tmp_path), key: value}, {})


def test_separate_paths_and_code(tmp_path: Path) -> None:
    home = tmp_path / "home"
    repository = tmp_path / "codigo"
    (repository / "src/contextdb").mkdir(parents=True)
    (repository / "pyproject.toml").touch()
    for config in (
        {"sqlite_path": str(home / "memory/indice.sqlite")},
        {"sqlite_path": str(home / "exchange/indice.sqlite")},
        {"exchange_root": str(home / "memory/otra")},
        {"memory_root": str(repository / "datos")},
        {"memory_root": str(tmp_path)},
    ):
        with pytest.raises(ConfigError):
            load_settings({"home": str(home), **config}, {})
    assert not home.exists()


@pytest.mark.parametrize("line", [
    b"schema_version = 100", b"output = true", b"memory_root = [", b"\xff", b"token = 'ficticio'",
])
def test_invalid_config_is_preserved(tmp_path: Path, line: bytes) -> None:
    path = tmp_path / "config.toml"
    path.write_bytes(line)
    with pytest.raises(ConfigError):
        load_settings({"home": str(tmp_path)}, {})
    assert path.read_bytes() == line


def test_global_options_and_version_ids_are_distinct() -> None:
    options = parse("--json memory show tienda --memory-id m --version-id e1 --current".split())
    assert options.json and options.current and options.version_id == "e1"
    assert not getattr(options, "version", False)
    with pytest.raises(UsageError):
        parse("memory update tienda --memory-id m --content otro".split())


@pytest.mark.parametrize("command", [
    "init", "doctor", "config", "config show", "project", "project create", "project show",
    "project list", "project export", "project import", "memory", "memory add", "memory show",
    "memory list", "memory update", "memory archive", "memory restore", "memory history",
    "memory resolve", "memory approve", "source", "source add", "source list", "source show",
    "index", "index status", "index refresh", "index recover", "index rebuild",
])
def test_spanish_help(command: str) -> None:
    with pytest.raises(HelpRequested) as help_text:
        parse([*command.split(), "--help"])
    assert f"contextdb {command}" in str(help_text.value)
    assert "Muestra esta ayuda" in str(help_text.value)
