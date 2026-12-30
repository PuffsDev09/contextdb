import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from contextdb.adapters.projection import SQLiteProjection
from contextdb.adapters.storage import FileStorage
from contextdb.adapters.storage.codec import encode_event
from contextdb.domain.errors import BranchConflictError
from contextdb.domain.models import (
    MemoryEvent, MemoryKind, MemoryLevel, MemoryStatus, Operation, Project,
)
from contextdb.ports.projection import MemoryQuery, Projection, ProjectionState, SourceReference


def test_initialize(store: FileStorage, path: Path) -> None:
    projection: Projection = SQLiteProjection(path, store)
    assert projection.status().state == ProjectionState.MISSING
    assert not path.exists()
    assert projection.initialize().state == ProjectionState.STALE
    with closing(sqlite3.connect(path)) as db:
        tables = {key for (key,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        assert tables == {"projection_metadata", "projects", "memories", "events", "sources"}
        indexes = {key for (key,) in db.execute("SELECT name FROM sqlite_schema WHERE type='index'")}
        assert {"events_by_memory", "events_by_position", "memories_by_status", "memories_by_level",
                "memories_by_kind", "active_context"} <= indexes
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    projection.index_project("tienda")
    result = projection.initialize()
    assert result.state is ProjectionState.CURRENT
    assert result.schema_version == 1
    assert (result.projects, result.memories, result.events) == (1, 1, 1)


def test_same_ids_in_two_projects(
    index: SQLiteProjection, store: FileStorage, sample_event: MemoryEvent
) -> None:
    store.create_project(Project("taller", "Taller Ñ", "es"))
    event = replace(sample_event, project_id="taller", author="otro")
    store.append_event(event)
    store.save_source("taller", "nota", "# Envío 🛒")
    assert index.status().state is ProjectionState.STALE
    assert index.list_sources("taller") == ()
    index.index_project("taller")
    assert index.list_projects() == store.list_projects()
    assert index.list_sources("tienda") == ()
    digest = sha256("# Envío 🛒".encode()).hexdigest()
    assert index.list_sources("taller") == (SourceReference("taller", "nota", digest),)
    assert index.list_events("tienda", sample_event.memory_id) == (sample_event.reference,)
    assert index.list_events("taller", event.memory_id) == (event.reference,)
    assert index.get_memory("taller", event.memory_id).memory.author == "otro"
    assert index.get_memory("tienda", event.memory_id).memory.author == sample_event.author
    assert index.get_memory("tienda", "ausente") is None
    assert index.list_memories("tienda' OR 1=1 --") == ()
    assert index.status().state is ProjectionState.CURRENT


def test_filters_and_pages(
    index: SQLiteProjection, store: FileStorage, sample_event: MemoryEvent
) -> None:
    for key, kind, level, status in [
        ("zz", "decision", "L2", "done"), ("a", "task", "L0", "active"),
        ("aa", "task", "L2", "active"), ("b", "decision", "L2", "proposed"),
        ("c", "task", "L0", "archived"),
    ]:
        store.append_event(replace(
            sample_event, memory_id=key, event_id=key,
            changes={"kind": kind, "level": level, "status": status, "content": key},
        ))
    index.index_project("tienda")

    def ids(**filters: object) -> list[str]:
        return [row.memory_id for row in index.list_memories("tienda", MemoryQuery(**filters))]

    assert ids() == ["a", "aa", "b", "c", "envio-gratis", "zz"]
    assert ids(limit=2, offset=2) == ["b", "c"]
    assert ids(limit=3) + ids(limit=3, offset=3) == ids()
    assert ids(offset=100) == []
    assert ids(level=MemoryLevel.L0) == ["a", "c"]
    assert ids(kind=MemoryKind.TASK) == ["a", "aa", "c"]
    assert ids(status=MemoryStatus.PROPOSED) == ["b"]
    assert ids(active_only=True) == ["a", "aa", "envio-gratis"]
    assert ids(active_only=True, status=MemoryStatus.DONE) == []
    assert ids(kind=MemoryKind.TASK, level=MemoryLevel.L0, status=MemoryStatus.ARCHIVED) == ["c"]
    assert ids(active_only=True, kind=MemoryKind.TASK, level=MemoryLevel.L2) == ["aa"]


def test_incremental_update_and_retry(
    store: FileStorage, path: Path, sample_event: MemoryEvent, change: MemoryEvent,
    index: SQLiteProjection, monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = replace(sample_event, memory_id="otra", event_id="otra")
    store.append_event(other)
    index.update_memory("tienda", "otra")
    # Una fecha anterior y un ID menor deben seguir ganando por dependencia.
    change = replace(change, at=sample_event.at - timedelta(days=1))
    current = store.append_event(change, expected_version="evt-001")
    original_read = store.read_history
    reads = []

    def record_read(project_id: str, memory_id: str) -> tuple[MemoryEvent, ...]:
        reads.append(memory_id)
        return original_read(project_id, memory_id)

    monkeypatch.setattr(store, "read_history", record_read)
    assert index.indexed_version("tienda", change.memory_id) == "evt-001"
    assert len(index.list_memories("tienda")) == 2
    assert not reads
    assert index.is_stale("tienda", change.memory_id)
    index.update_memory("tienda", change.memory_id)
    before = path.read_bytes()
    index.update_memory("tienda", change.memory_id)
    assert path.read_bytes() == before
    assert reads == [change.memory_id] * 3
    assert index.get_memory("tienda", change.memory_id).memory == current
    assert current.summary is None
    assert index.indexed_version("tienda", change.memory_id) == "a"
    assert index.list_events("tienda", change.memory_id) == (sample_event.reference, change.reference)
    assert index.get_memory("tienda", "otra").memory == store.get_memory("tienda", "otra")
    assert not index.is_stale("tienda", change.memory_id)


def test_archive_restore(
    store: FileStorage, index: SQLiteProjection, change: MemoryEvent
) -> None:
    archive = replace(change, event_id="archive", parents=("a",), op=Operation.ARCHIVE, changes={})
    restore = replace(
        archive, event_id="restore", op=Operation.RESTORE, parents=("archive",),
        changes={"status": "active"},
    )
    for event in (change, archive, restore):
        expected = store.append_event(event, expected_version=event.parents[0])
        index.update_memory("tienda", event.memory_id)
        assert index.get_memory("tienda", event.memory_id).memory == expected
        result = index.list_memories("tienda", MemoryQuery(active_only=True))
        assert bool(result) == (event != archive)
    assert len(index.list_events("tienda", "envio-gratis")) == 4


def test_conflict_and_resolution(
    index: SQLiteProjection, store: FileStorage, change: MemoryEvent, sample_event: MemoryEvent
) -> None:
    store.append_event(change, expected_version="evt-001")
    index.update_memory("tienda", change.memory_id)
    branch = replace(change, event_id="b", changes={"content": "Desde S/ 200."})
    folder = store.root / "projects/tienda/events/envio-gratis"
    (folder / "b.json").write_bytes(encode_event(branch))
    assert index.is_stale("tienda", change.memory_id)
    with pytest.raises(BranchConflictError):
        store.get_memory("tienda", change.memory_id)
    index.rebuild()
    row = index.get_memory("tienda", change.memory_id)
    assert row.conflicted and row.tips == ("a", "b")
    assert index.indexed_version("tienda", change.memory_id) is None
    assert index.list_memories("tienda") == (row,)
    assert index.list_memories("tienda", MemoryQuery(active_only=True)) == ()
    assert index.status().conflicts == 1
    assert set(index.list_events("tienda", change.memory_id)) == {
        sample_event.reference, change.reference, branch.reference,
    }
    resolve = replace(sample_event, op=Operation.RESOLVE, event_id="choice", parents=("a", "b"))
    chosen = store.append_event(resolve)
    index.update_memory("tienda", change.memory_id)
    assert index.status().conflicts == 0
    assert index.list_memories("tienda", MemoryQuery(active_only=True))[0].memory == chosen
