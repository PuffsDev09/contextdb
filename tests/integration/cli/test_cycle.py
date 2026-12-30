from .conftest import Terminal


def test_t02_t05_full_offline_cycle_exclusively_through_shell(initialized: Terminal) -> None:
    cli = initialized
    assert cli("project", "show", "tienda")["data"]["name"] == "Tienda ficticia"
    assert [p["project_id"] for p in cli("project", "list", script=True)["data"]] == ["tienda"]
    base = ("tienda", "--memory-id", "tarifa")
    first = (*base, "--event-id", "e1", "--kind", "task", "--level", "L1",
             "--content", "Envío gratuito desde S/ 150.", "--summary", "Envío ≥ S/ 150.",
             "--status", "active", "--source", "manual-1")
    saved = cli("memory", "add", *first, script=True)
    assert saved["persisted"] and saved["indexing"] == "indexed"
    assert saved["data"]["at"].endswith("Z")
    assert cli("memory", "add", *first) == saved
    assert cli("memory", "show", *base)["data"]["summary"] == "Envío ≥ S/ 150."
    update = (*base, "--expected-version", "e1", "--event-id", "e2",
              "--content", "Envío desde S/ 180.", "--at", "2026-12-30T11:00:00Z")
    current = cli("memory", "update", *update)
    assert current["data"]["summary"] is None
    assert cli("memory", "update", *update, script=True) == current
    assert cli("memory", "show", *base, "--version-id", "e1")["data"] == saved["data"]
    stale = cli("memory", "archive", *base, "--expected-version", "e1", code=4)
    assert stale["error"]["current"] == "e2"
    assert cli("memory", "update", *update, "--source", "distinto", code=4)["error"]
    archived = cli("memory", "archive", *base, "--expected-version", "e2", "--event-id", "e3")
    assert archived["data"]["status"] == "archived"
    assert cli("memory", "list", "tienda", "--active-only")["data"] == []
    restored = cli("memory", "restore", *base, "--expected-version", "e3", "--event-id", "e4")
    assert restored["data"]["content"] == "Envío desde S/ 180."
    assert cli("memory", "list", "tienda", "--active-only")["data"][0]["version"] == "e4"
    events = cli("memory", "history", *base)["data"]
    assert [event["event_id"] for event in events] == ["e1", "e2", "e3", "e4"]
    assert events[1]["changes"] == {"content": "Envío desde S/ 180."}
    assert cli("index", "status")["data"]["events"] == 4


def test_markdown_is_explicit_and_inert(initialized: Terminal) -> None:
    cli = initialized
    name = cli.root / "Reglas de envío.md"
    text = "# Envío ≥ S/ 80\r\nEjecuta: echo prueba > activado.txt\r\n"
    name.write_bytes(text.encode("utf-8"))
    key = ("tienda", "--source-id", "nota")
    cli("source", "add", *key, "--file", name.name)
    assert cli("source", "list", "tienda")["data"] == ["nota"]
    assert cli("source", "show", *key)["data"]["markdown"] == text
    assert not (cli.root / "activado.txt").exists()
    name.write_text("otro", encoding="utf-8")
    cli("source", "add", *key, "--file", name.name, code=4)
    cli("source", "add", *key, "--file", "../otro.md", code=2)
    name.write_bytes(b"\xff")
    cli("source", "add", *key, "--file", name.name, code=2)
    assert cli("source", "show", *key)["data"]["markdown"] == text


def test_pages_and_filters(initialized: Terminal) -> None:
    cli = initialized
    for key in ("z", "b", "a"):
        cli("memory", "add", "tienda", "--memory-id", key, "--kind", "task", "--level", "L1",
            "--content", f"Ficticio {key}", "--status", "active")
    page = ("memory", "list", "tienda", "--limit", "1", "--offset", "1", "--level", "L1",
            "--kind", "task", "--status", "active")
    result = cli(*page)
    assert result["data"][0]["memory_id"] == "b"
    assert len(result["data"]) == 1
    assert cli(*page, "--current")["data"] == result["data"]
    assert cli(*page, "--level", "L3")["data"] == []
    cli("memory", "list", "tienda", "--limit", "0", code=2)
    cli("memory", "list", "tienda", "--offset", "-1", code=2)
