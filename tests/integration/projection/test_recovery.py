import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from contextdb.adapters.projection import SQLiteProjection
from contextdb.adapters.storage import FileStorage
from contextdb.adapters.storage.codec import encode_event
from contextdb.domain.errors import DuplicateEventError, InvalidEventError, VersionConflictError
from contextdb.domain.models import MemoryEvent
from contextdb.ports.projection import (
    MemoryChange,
    ProjectionBusyError,
    ProjectionError,
    ProjectionState,
    ProjectionUnavailableError,
)
from contextdb.ports.storage import CorruptDataError, UnsafePathError


def snapshot(store: FileStorage) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in (store.root / "projects").rglob("*") if path.is_file()}


def test_t07_saved_before_failure(
    store: FileStorage, index: SQLiteProjection, change: MemoryEvent, path: Path
) -> None:
    expected = store.append_event(change, expected_version="evt-001")
    originals = snapshot(store)
    with closing(sqlite3.connect(path)) as blocker:
        blocker.execute("BEGIN EXCLUSIVE")
        with pytest.raises(ProjectionBusyError):
            SQLiteProjection(path, store, timeout=0.02).update_memory("tienda", change.memory_id)
        blocker.rollback()
    assert store.get_memory("tienda", change.memory_id) == expected
    assert index.is_stale("tienda", change.memory_id)
    assert index.indexed_version("tienda", change.memory_id) == "evt-001"
    with pytest.raises(VersionConflictError):
        store.append_event(replace(change, event_id="other"), expected_version="evt-001")
    restart = SQLiteProjection(path, store)
    report = restart.initialize()
    assert report.state is ProjectionState.STALE
    assert report.changes == (MemoryChange("tienda", change.memory_id, ("a",), (), ()),)
    restart.update_memory("tienda", change.memory_id)
    restart.update_memory("tienda", change.memory_id)
    assert restart.get_memory("tienda", change.memory_id).memory == expected
    assert restart.status().events == 2
    assert restart.status().state is ProjectionState.CURRENT
    assert snapshot(store) == originals


@pytest.mark.parametrize("damage", ["delete", "truncate", "garbage", "version", "metadata", "table"])
def test_recover_index(
    store: FileStorage, index: SQLiteProjection, path: Path, change: MemoryEvent, damage: str
) -> None:
    store.append_event(change, expected_version="evt-001")
    store.save_source("tienda", "manual", "Envío de prueba")
    index.index_project("tienda")
    before = snapshot(store)
    if damage == "delete":
        path.unlink()
        expected = ProjectionState.MISSING
    elif damage in ("truncate", "garbage"):
        path.write_bytes(b"bad data" if damage == "garbage" else b"")
        expected = ProjectionState.CORRUPT
    else:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute({
                "version": "PRAGMA user_version=908",
                "metadata": "UPDATE projection_metadata SET schema_version=908",
                "table": "DROP TABLE sources",
            }[damage])
        expected = ProjectionState.CORRUPT if damage == "table" else ProjectionState.INCOMPATIBLE
    assert index.status().state is expected
    if damage in ("version", "metadata"):
        with pytest.raises(ProjectionUnavailableError):
            index.index_project("tienda")
    index.rebuild()
    index.rebuild()
    assert index.status().state is ProjectionState.CURRENT
    assert index.status().events == 2
    assert index.status().sources == 1
    assert index.get_memory("tienda", change.memory_id).memory == store.get_memory(
        "tienda", change.memory_id
    )
    assert snapshot(store) == before


def test_detect_missing_and_modified_event(
    index: SQLiteProjection, store: FileStorage, sample_event: MemoryEvent, change: MemoryEvent
) -> None:
    store.append_event(change, expected_version="evt-001")
    index.update_memory("tienda", change.memory_id)
    folder = store.root / "projects/tienda/events/envio-gratis"
    (folder / "a.json").unlink()
    (folder / "evt-001.json").write_bytes(encode_event(replace(sample_event, author="otra")))
    report = index.status()
    assert report.changes == (MemoryChange("tienda", change.memory_id, (), ("a",), ("evt-001",)),)
    assert index.is_stale("tienda", change.memory_id)
    index.update_memory("tienda", change.memory_id)
    assert index.list_events("tienda", change.memory_id) == (sample_event.reference,)
    assert index.get_memory("tienda", change.memory_id).memory.author == "otra"
    assert index.status().state is ProjectionState.CURRENT


def test_memory_removed(index: SQLiteProjection, store: FileStorage) -> None:
    (store.root / "projects/tienda/events/envio-gratis/evt-001.json").unlink()
    assert index.status().changes[0].removed == ("evt-001",)
    assert index.is_stale("tienda", "envio-gratis")
    index.update_memory("tienda", "envio-gratis")
    assert index.list_memories("tienda") == ()
    assert index.status().state is ProjectionState.CURRENT


def test_external_source_change(index: SQLiteProjection, store: FileStorage) -> None:
    store.save_source("tienda", "nota", "# A")
    index.index_project("tienda")
    first = index.list_sources("tienda")
    path = store.root / "projects/tienda/sources/nota.md"
    path.write_text("# B", encoding="utf-8")
    assert index.status().state is ProjectionState.STALE
    index.index_project("tienda")
    assert index.list_sources("tienda") != first
    path.unlink()
    index.index_project("tienda")
    assert index.list_sources("tienda") == ()


@pytest.mark.parametrize("action", ["rebuild", "index_project", "update_memory"])
def test_rollback_after_sql_failure(
    index: SQLiteProjection, store: FileStorage, path: Path, change: MemoryEvent, action: str
) -> None:
    initial = index.get_memory("tienda", change.memory_id)
    store.append_event(change, expected_version="evt-001")
    before = snapshot(store)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TRIGGER interrupt BEFORE INSERT ON events WHEN NEW.event_id='a'
                      BEGIN SELECT RAISE(ABORT, 'fallo al insertar'); END""")
    with pytest.raises(ProjectionError, match="fallo al insertar"):
        if action == "rebuild":
            index.rebuild()
        elif action == "index_project":
            index.index_project("tienda")
        else:
            index.update_memory("tienda", change.memory_id)
    assert index.get_memory("tienda", change.memory_id) == initial
    assert index.status().events == 1
    assert snapshot(store) == before


def test_bad_original_preserves_previous_index(
    store: FileStorage, index: SQLiteProjection, sample_event: MemoryEvent
) -> None:
    previous = index.list_memories("tienda")
    store.append_event(replace(sample_event, memory_id="segunda", event_id="nueva"))
    bad = store.root / "projects/tienda/events/segunda/nueva.json"
    bad.write_bytes(b"{")
    originals = snapshot(store)
    with pytest.raises(CorruptDataError):
        index.rebuild()
    assert index.list_memories("tienda") == previous
    with pytest.raises(CorruptDataError):
        index.status()
    assert snapshot(store) == originals


def test_failed_new_build_is_not_published(
    store: FileStorage, path: Path, change: MemoryEvent
) -> None:
    path.parent.mkdir()
    path.write_bytes(b"indisponible")
    folder = store.root / "projects/tienda/events/envio-gratis"
    (folder / "a.json").write_bytes(encode_event(replace(change, parents=("missing",))))
    with pytest.raises(InvalidEventError, match="Faltan padres"):
        SQLiteProjection(path, store).rebuild()
    assert path.read_bytes() == b"indisponible"
    assert not list(path.parent.rglob("build.sqlite"))


def test_duplicate_ids_across_memories(
    store: FileStorage, index: SQLiteProjection, sample_event: MemoryEvent
) -> None:
    folder = store.root / "projects/tienda/events/otra"
    folder.mkdir()
    (folder / "evt-001.json").write_bytes(encode_event(replace(sample_event, memory_id="otra")))
    with pytest.raises(DuplicateEventError):
        index.rebuild()
    assert index.status().memories == 1


def test_location_guard(store: FileStorage) -> None:
    with pytest.raises(ValueError):
        SQLiteProjection(store.root / "projects" / "indice.sqlite", store)
    assert not list(store.root.rglob("*.sqlite"))


def test_foreign_database_is_preserved(store: FileStorage, path: Path) -> None:
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE unrelated (sample TEXT)")
        db.execute("INSERT INTO unrelated VALUES ('ficticio')")
    before = path.read_bytes()
    with pytest.raises(ProjectionError, match="ajenas"):
        SQLiteProjection(path, store).rebuild()
    assert path.read_bytes() == before


def test_unsafe_original_is_a_storage_error(store: FileStorage, index: SQLiteProjection) -> None:
    original = store.root / "projects/tienda/project.json"
    (store.root / "copy.json").hardlink_to(original)
    with pytest.raises(UnsafePathError):
        index.rebuild()
    assert len(index.list_projects()) == 1


def test_append_keeps_prior_references(
    store: FileStorage, path: Path, index: SQLiteProjection, change: MemoryEvent
) -> None:
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TRIGGER guard BEFORE DELETE ON events
                      BEGIN SELECT RAISE(ABORT, 'se eliminó un evento'); END""")
    store.append_event(change, expected_version="evt-001")
    index.update_memory("tienda", change.memory_id)
    assert index.status().events == 2


def test_modified_same_id_detected_without_timestamp(
    store: FileStorage, index: SQLiteProjection, sample_event: MemoryEvent
) -> None:
    path = store.root / "projects/tienda/events/envio-gratis/evt-001.json"
    path.write_bytes(encode_event(replace(sample_event, author="distinto")))
    assert index.is_stale("tienda", sample_event.memory_id)
    assert index.status().changes[0].modified == (sample_event.event_id,)
    index.update_memory("tienda", sample_event.memory_id)
    assert index.status().state is ProjectionState.CURRENT
    assert index.get_memory("tienda", sample_event.memory_id).memory.author == "distinto"


@pytest.mark.parametrize("statement", [
    "UPDATE memories SET content='contenido ajeno al historial'",
    "UPDATE memories SET status='archived'",
    "UPDATE events SET author='autor cambiado'",
    "UPDATE events SET is_tip=0",
])
def test_audit_checks_projected_values_even_when_event_digests_match(
    store: FileStorage, path: Path, index: SQLiteProjection, sample_event: MemoryEvent, statement: str
) -> None:
    before = snapshot(store)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(statement)
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
    assert index.is_stale("tienda", sample_event.memory_id)
    assert index.status().state is ProjectionState.STALE
    index.update_memory("tienda", sample_event.memory_id)
    assert index.get_memory("tienda", sample_event.memory_id).memory == store.get_memory(
        "tienda", sample_event.memory_id
    )
    assert index.status().state is ProjectionState.CURRENT
    assert snapshot(store) == before


def test_invalid_index_value_is_not_reported_as_original_error(
    store: FileStorage, path: Path, index: SQLiteProjection
) -> None:
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE events SET at='fecha dañada'")
    with pytest.raises(ProjectionUnavailableError) as failure:
        index.get_memory("tienda", "envio-gratis")
    assert failure.value.state is ProjectionState.CORRUPT
    assert store.get_memory("tienda", "envio-gratis").version == "evt-001"
    index.rebuild()
    assert index.status().state is ProjectionState.CURRENT
