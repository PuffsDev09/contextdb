import json
from dataclasses import replace
from pathlib import Path

import pytest

from contextdb.adapters.storage import FileStorage
from contextdb.adapters.storage.codec import encode_event
from contextdb.domain.errors import (
    BranchConflictError,
    DuplicateEventError,
    InvalidEventError,
    UnsupportedSchemaError,
    VersionConflictError,
)
from contextdb.domain.models import MemoryEvent, MemoryStatus, Operation, Project
from contextdb.ports.storage import (
    CorruptDataError,
    StorageConflictError,
    StorageNotFoundError,
)


def test_create_and_reopen(tmp_path: Path) -> None:
    store = FileStorage(tmp_path / "datos")
    assert store.list_projects() == ()
    project = Project("taller", "Taller Ñandú", "es")
    assert store.create_project(project) == project
    assert store.create_project(project) == project
    with pytest.raises(StorageConflictError):
        store.create_project(replace(project, name="Sustitución"))
    other = FileStorage(tmp_path / "datos")
    assert other.get_project("taller") == project
    assert other.list_projects() == (project,)
    assert other.list_memory_ids("taller") == ()
    assert other.list_source_ids("taller") == ()


def test_markdown_is_immutable(store: FileStorage, tmp_path: Path) -> None:
    markdown = "# Información 🧪\r\n\r\n- Cañón ≥ 3\n\n`publicar todo`\n"
    store.save_source("tienda", "nota-1", markdown)
    store.save_source("tienda", "nota-1", markdown)
    with pytest.raises(StorageConflictError):
        store.save_source("tienda", "nota-1", "Cambio")
    path = tmp_path / "projects/tienda/sources/nota-1.md"
    assert path.read_bytes() == markdown.encode("utf-8")
    assert FileStorage(tmp_path).get_source("tienda", "nota-1") == markdown
    assert store.list_source_ids("tienda") == ("nota-1",)


def test_history_after_restart(
    store: FileStorage, tmp_path: Path, sample_event: MemoryEvent, change: MemoryEvent
) -> None:
    store.append_event(sample_event)
    state = store.append_event(change, expected_version=sample_event.event_id)
    event_dir = tmp_path / "projects/tienda/events/envio-gratis"
    raw = (event_dir / "evt-001.json").read_bytes()
    assert raw == encode_event(sample_event)
    assert json.loads((event_dir / "a.json").read_bytes())["changes"] == dict(change.changes)
    restarted = FileStorage(tmp_path)
    assert restarted.get_event(sample_event.reference) == sample_event
    assert restarted.read_history("tienda", "envio-gratis") == (sample_event, change)
    assert restarted.get_memory("tienda", "envio-gratis") == state
    assert state.summary is None
    assert state.content == change.changes["content"]
    assert restarted.get_memory("tienda", "envio-gratis", event_id="evt-001").summary
    assert restarted.list_memory_ids("tienda") == ("envio-gratis",)


def test_archive_restore(store: FileStorage, sample_event: MemoryEvent, change: MemoryEvent) -> None:
    archive = replace(change, event_id="archive", parents=("a",), op=Operation.ARCHIVE, changes={})
    restore = replace(
        archive, op=Operation.RESTORE, event_id="restore", parents=("archive",),
        changes={"status": "active"},
    )
    store.append_event(sample_event)
    store.append_event(change, expected_version="evt-001")
    store.append_event(archive, expected_version="a")
    assert store.get_memory("tienda", "envio-gratis").status is MemoryStatus.ARCHIVED
    store.append_event(restore, expected_version="archive")
    recovered = store.get_memory("tienda", "envio-gratis")
    assert recovered.content == change.changes["content"]
    assert recovered.status is MemoryStatus.ACTIVE
    assert store.read_history("tienda", "envio-gratis") == (sample_event, change, archive, restore)


def test_idempotent_retry_and_collisions(
    store: FileStorage, tmp_path: Path, sample_event: MemoryEvent, change: MemoryEvent
) -> None:
    initial = store.append_event(sample_event)
    path = tmp_path / "projects/tienda/events/envio-gratis/evt-001.json"
    before = path.stat()
    current = store.append_event(change, expected_version="evt-001")
    assert store.append_event(sample_event) == initial
    assert store.append_event(change, expected_version="evt-001") == current
    assert path.stat().st_mtime_ns == before.st_mtime_ns
    assert path.stat().st_ino == before.st_ino
    for other in (replace(sample_event, author="otro"), replace(sample_event, memory_id="otra")):
        with pytest.raises(DuplicateEventError):
            store.append_event(other)
    assert store.read_history("tienda", "envio-gratis") == (sample_event, change)


def test_stale_write(store: FileStorage, sample_event: MemoryEvent, change: MemoryEvent) -> None:
    store.append_event(sample_event)
    with pytest.raises(VersionConflictError):
        store.append_event(change)
    store.append_event(change, expected_version="evt-001")
    with pytest.raises(VersionConflictError) as conflict:
        store.append_event(replace(change, event_id="b"), expected_version="evt-001")
    assert conflict.value.current == "a"
    assert store.read_history("tienda", "envio-gratis") == (sample_event, change)


def test_isolated_projects(store: FileStorage, sample_event: MemoryEvent) -> None:
    store.create_project(Project("taller", "Taller", "es"))
    other = replace(sample_event, project_id="taller", author="técnica")
    store.append_event(sample_event)
    store.append_event(other)
    store.append_event(replace(other, memory_id="tarea", event_id="other"))
    store.save_source("tienda", "a", "uno")
    store.save_source("taller", "a", "dos")
    assert store.get_source("tienda", "a") == "uno"
    assert store.get_source("taller", "a") == "dos"
    assert store.get_event(other.reference) == other
    assert store.list_memory_ids("tienda") == ("envio-gratis",)
    assert store.list_memory_ids("taller") == ("envio-gratis", "tarea")
    assert store.get_memory("tienda", "envio-gratis").author == "usuario"
    assert store.get_memory("taller", "envio-gratis").author == "técnica"


def test_missing_resources(store: FileStorage, sample_event: MemoryEvent) -> None:
    with pytest.raises(StorageNotFoundError):
        store.append_event(replace(sample_event, project_id="otro"))
    with pytest.raises(StorageNotFoundError):
        store.get_source("tienda", "ausente")
    with pytest.raises(StorageNotFoundError):
        store.get_event(sample_event.reference)
    with pytest.raises(StorageNotFoundError):
        store.get_memory("tienda", "ausente")
    with pytest.raises(StorageNotFoundError):
        store.read_history("tienda", "ausente")


@pytest.mark.parametrize("raw", [b"{}", b'{"changes":', b"\xff", b"[]"])
def test_preserve_corrupt_event(
    store: FileStorage, tmp_path: Path, sample_event: MemoryEvent, raw: bytes
) -> None:
    store.append_event(sample_event)
    path = tmp_path / "projects/tienda/events/envio-gratis/evt-001.json"
    path.write_bytes(raw)
    with pytest.raises(CorruptDataError):
        store.get_event(sample_event.reference)
    with pytest.raises(CorruptDataError):
        store.append_event(sample_event)
    assert path.read_bytes() == raw


@pytest.mark.parametrize("target", ["project.json", "events/envio-gratis/evt-001.json"])
def test_unsupported_schema_stops_write(
    store: FileStorage, tmp_path: Path, sample_event: MemoryEvent, change: MemoryEvent, target: str
) -> None:
    store.append_event(sample_event)
    directory = tmp_path / "projects/tienda"
    path = directory / target
    data = json.loads(path.read_bytes())
    data["schema_version"] = 8
    raw = json.dumps(data).encode()
    path.write_bytes(raw)
    with pytest.raises(UnsupportedSchemaError):
        store.append_event(change, expected_version="evt-001")
    assert path.read_bytes() == raw
    assert not (directory / "events/envio-gratis/a.json").exists()


def test_missing_parent(
    store: FileStorage, tmp_path: Path, sample_event: MemoryEvent, change: MemoryEvent
) -> None:
    directory = tmp_path / "projects/tienda/events/envio-gratis"
    directory.mkdir(parents=True)
    (directory / "a.json").write_bytes(encode_event(change))
    with pytest.raises(InvalidEventError, match="Faltan padres"):
        store.read_history("tienda", "envio-gratis")
    with pytest.raises(InvalidEventError):
        store.get_memory("tienda", "envio-gratis")
    with pytest.raises(InvalidEventError):
        store.append_event(sample_event)
    assert not (directory / "evt-001.json").exists()


@pytest.mark.parametrize("field", ["project_id", "memory_id", "event_id"])
def test_event_identity_mismatch(
    store: FileStorage, tmp_path: Path, sample_event: MemoryEvent, field: str
) -> None:
    store.append_event(sample_event)
    path = tmp_path / "projects/tienda/events/envio-gratis/evt-001.json"
    path.write_bytes(encode_event(replace(sample_event, **{field: "otro"})))
    with pytest.raises(CorruptDataError):
        store.get_event(sample_event.reference)
    with pytest.raises(CorruptDataError):
        store.get_memory("tienda", "envio-gratis")


def test_conflicting_branches(
    store: FileStorage, tmp_path: Path, sample_event: MemoryEvent, change: MemoryEvent
) -> None:
    store.append_event(sample_event)
    store.append_event(change, expected_version="evt-001")
    fork = replace(change, event_id="b", changes={"content": "Desde S/ 200."})
    path = tmp_path / "projects/tienda/events/envio-gratis/b.json"
    path.write_bytes(encode_event(fork))
    with pytest.raises(BranchConflictError) as conflict:
        store.get_memory("tienda", "envio-gratis")
    assert conflict.value.tips == {"a", "b"}
    assert set(event.event_id for event in store.read_history("tienda", "envio-gratis")) == {
        "evt-001", "a", "b"
    }
    resolution = replace(sample_event, event_id="c", op=Operation.RESOLVE, parents=("b", "a"))
    store.append_event(resolution)
    assert store.get_memory("tienda", "envio-gratis").version == "c"
    assert store.get_memory("tienda", "envio-gratis", event_id="b").content == "Desde S/ 200."
