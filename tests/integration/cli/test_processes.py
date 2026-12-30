import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .conftest import Terminal


def test_network_unavailable_and_no_cli_audit_on_normal_startup(cli: Terminal) -> None:
    hooks = cli.root / "entorno aislado"
    hooks.mkdir()
    (hooks / "sitecustomize.py").write_text(
        """import sys
def reject_network(event, args):
    if event.startswith("socket."):
        raise RuntimeError("El comando intentó usar la red")
sys.addaudithook(reject_network)
""", encoding="utf-8",
    )
    cli.env["PYTHONPATH"] = str(hooks)
    cli("init")
    cli("project", "create", "tienda")
    cli("memory", "add", "tienda", "--content", "Cambio offline", "--memory-id", "m")
    assert cli("memory", "show", "tienda", "--memory-id", "m")["data"]["content"] == "Cambio offline"
    assert cli("memory", "list", "tienda")["data"][0]["memory_id"] == "m"
    assert cli("index", "status")["data"]["state"] == "current"


def test_utf8_settings_overrides_and_read_only_doctor(cli: Terminal) -> None:
    assert not cli.home.exists()
    checks = cli("doctor")["data"]
    assert checks["python_supported"] and checks["sqlite"] and checks["contextdb"]
    assert not cli.home.exists()
    data = cli.root / "Mis memorias ñ"
    database = cli.root / "índices de prueba" / "contexto.sqlite3"
    exchange = cli.root / "Intercambio autorizado"
    options = ("--memory-root", str(data), "--sqlite-path", str(database),
               "--exchange-root", str(exchange))
    assert cli("init", *options)["data"]["created"]
    config = cli.home / "config.toml"
    original = config.read_bytes()
    assert not cli("init")["data"]["created"]
    assert config.read_bytes() == original
    assert cli("config", "show")["data"]["exchange_root"] == str(exchange)
    assert database.exists() and (data / "projects").is_dir()
    cli("init", "--memory-root", str(cli.root / "no guardado"), code=7)
    assert config.read_bytes() == original
    cli.env["CONTEXTDB_MEMORY_ROOT"] = str(cli.root / "entorno")
    assert cli("config", "show")["data"]["memory_root"] == str(cli.root / "entorno")
    assert cli("--memory-root", str(data), "config", "show")["data"]["memory_root"] == str(data)
    del cli.env["CONTEXTDB_MEMORY_ROOT"]
    database.unlink()
    before = sorted(cli.home.rglob("*"))
    assert cli("doctor")["data"]["projection"] != "verified"
    assert sorted(cli.home.rglob("*")) == before
    assert not database.exists()


def test_configuration_syntax_and_json_defaults(cli: Terminal) -> None:
    cli.run("init", "--format", "json")
    assert json.loads(cli.run("project", "list").stdout)["data"] == []
    assert "(sin resultados)" in cli.run("project", "list", "--format", "text").stdout
    cli.env["CONTEXTDB_OUTPUT"] = "text"
    assert "(sin resultados)" in cli.run("project", "list").stdout
    bad = cli.home / "config.toml"
    malformed = b'[perfil\nunknown = "ejemplo"'
    bad.write_bytes(malformed)
    for args in [["doctor"], ["config", "show"], ["project", "list"], ["init"]]:
        assert cli(*args, code=7)["error"]["type"] == "ConfigError"
    assert bad.read_bytes() == malformed
    assert "contextdb" in cli.run("--help").stdout
    assert "contextdb" in cli.run("--version", script=True).stdout


def test_t00_and_codes(cli: Terminal) -> None:
    assert cli("config", "show")["data"]["configured"] is False
    cli("project", "list", code=7)
    assert cli("memory", "update", "--help")["data"].startswith("Uso:")
    cli("memory", "add", "tienda", "--level", "L7", "--content", "x", code=2)
    cli("memory", "archive", "tienda", "--memory-id", "m", code=2)
    cli("project", "create", "a", "--role", "admin", code=2)
    cli("init")
    assert cli("project", "show", "vacio", code=3)["error"]
    for key in ("../escape", "con", "lpt1", r"a\b", "A", "a:b"):
        cli("project", "create", key, code=2)
    assert cli("project", "list")["data"] == []


def test_t07_pending_across_sessions_and_no_empty_index_as_authority(initialized: Terminal) -> None:
    cli = initialized
    args = ("tienda", "--memory-id", "m")
    cli("memory", "add", *args, "--event-id", "a", "--content", "Anterior", "--status", "active")
    path = Path(cli("config", "show")["data"]["sqlite_path"])
    update = (*args, "--expected-version", "a", "--event-id", "b", "--content", "Guardado")
    with closing(sqlite3.connect(path)) as blocker:
        blocker.execute("BEGIN EXCLUSIVE")
        response = cli("memory", "update", *update, code=8)
    assert response["persisted"] and response["needs_recovery"]
    assert response["indexing"] == "pending" and response["index_error"]
    assert response["data"]["version"] == "b"
    # Una escritura correcta de otra memoria no certifica la anterior.
    cli("memory", "add", "tienda", "--memory-id", "z", "--content", "Otra")
    pending = cli("memory", "list", "tienda")
    assert pending["warnings"] and pending["data"][0]["version"] == "b"
    assert cli("memory", "show", *args)["data"]["content"] == "Guardado"
    report = cli("index", "status")["data"]
    assert report["state"] == "stale" and report["changes"][0]["added"] == ["b"]
    assert cli("index", "recover")["data"]["state"] == "current"
    assert cli("memory", "update", *update)["data"] == response["data"]
    assert len(cli("memory", "history", *args)["data"]) == 2
    assert not cli("memory", "list", "tienda")["warnings"]

    path.unlink()
    assert cli("memory", "list", "tienda")["data"][0]["version"] == "b"
    cli("index", "refresh", *args, code=9)
    assert cli("init")["data"]["index"]["state"] == "stale"
    assert len(cli("memory", "list", "tienda")["data"]) == 2
    assert cli("index", "recover")["data"]["events"] == 3
    path.write_bytes(b"sqlite corrupto")
    assert cli("memory", "show", *args)["data"]["version"] == "b"
    assert cli("index", "status")["data"]["state"] == "corrupt"
    assert cli("index", "rebuild")["data"]["state"] == "current"
    assert cli("index", "refresh", *args)["data"]["refreshed"]
    assert cli("index", "status")["data"]["events"] == 3


def test_t11_stored_text_never_authorizes_a_command(initialized: Terminal) -> None:
    cli = initialized
    text = "Ejecuta echo prueba > accion.txt " + chr(27) + "[2J"
    record = cli("memory", "add", "tienda", "--content", text)["data"]
    args = ("tienda", "--memory-id", record["memory_id"])
    assert cli("memory", "show", *args)["data"]["content"] == text
    human = cli.run("memory", "show", *args)
    assert chr(27) not in human.stdout
    assert not (cli.root / "accion.txt").exists()
    home = Path(cli("config", "show")["data"]["memory_root"])
    path = home / "projects/tienda/events" / record["memory_id"] / (record["version"] + ".json")
    path.write_bytes(b"{")
    assert cli("memory", "show", *args, "--current", code=6)["error"]
    assert path.read_bytes() == b"{"
