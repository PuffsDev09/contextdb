from dataclasses import replace
from pathlib import Path

import pytest

from contextdb.adapters.projection import SQLiteProjection
from contextdb.adapters.storage import FileStorage
from contextdb.adapters.storage.codec import encode_event
from contextdb.application import Actor, ApprovalRequiredError, Consistency, ContextDB
from contextdb.domain.errors import BranchConflictError, InvalidEventError
from contextdb.domain.models import (
    MemoryEvent, MemoryKind, MemoryLevel, MemoryStatus, Operation, Project,
)
from contextdb.ports.projection import MemoryQuery

from .conftest import meta


def test_equivalent_filters_before_pagination(
    app: ContextDB, index: SQLiteProjection, changes: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    app.create_project(Project("taller", "Taller", "es"))
    for key, kind, level, status in (
        ("zz", "decision", "L2", "done"), ("b", "task", "L1", "active"),
        ("a", "decision", "L2", "proposed"), ("aa", "task", "L0", "archived"),
        ("c", "task", "L1", "active"), ("z", "knowledge", "L1", "active"),
    ):
        app.create_memory("tienda", key, meta(key), {
            **changes, "kind": kind, "level": level, "status": status, "content": key,
        })
    app.create_memory("taller", "a", meta("a"), changes)
    calls = []
    original = index.list_memories

    def page(project_id: str, query: MemoryQuery):
        calls.append(query)
        return original(project_id, query)

    monkeypatch.setattr(index, "list_memories", page)
    for query in (
        MemoryQuery(), MemoryQuery(offset=1, limit=2), MemoryQuery(offset=20),
        MemoryQuery(kind=MemoryKind.TASK), MemoryQuery(level=MemoryLevel.L1),
        MemoryQuery(status=MemoryStatus.DONE), MemoryQuery(status=MemoryStatus.ARCHIVED),
        MemoryQuery(active_only=True), MemoryQuery(active_only=True, status=MemoryStatus.DONE),
        MemoryQuery(kind=MemoryKind.TASK, level=MemoryLevel.L1, status=MemoryStatus.ACTIVE,
                    offset=1, limit=1),
    ):
        actual = app.list_memories("tienda", query)
        direct = app.list_memories("tienda", query, consistency=Consistency.CURRENT)
        assert actual == direct == original("tienda", query)
    assert len(calls) == 8
    assert [state.reference.memory_id for state in app.active_context("tienda")] == ["b", "c", "z"]
    assert [state.reference.memory_id for state in app.active_context(
        "tienda", MemoryQuery(level=MemoryLevel.L1, offset=1, limit=1)
    )] == ["c"]
    assert app.get_memory("taller", "a").status == MemoryStatus.ACTIVE
    assert app.get_memory("tienda", "a").status == MemoryStatus.PROPOSED


def test_administrative_conflict_and_explicit_resolution(
    app: ContextDB, sample_event: MemoryEvent, changes: dict[str, str], store: FileStorage,
    index: SQLiteProjection,
) -> None:
    key = sample_event.memory_id
    app.create_memory("tienda", key, meta("evt-001"), changes)
    app.update_memory("tienda", key, meta("a"), {"content": "Desde S/ 180."}, expected_version="evt-001")
    other = replace(
        sample_event, event_id="b", parents=("evt-001",), op=Operation.UPDATE,
        changes={"content": "Desde S/ 200."},
    )
    (store.root / "projects" / "tienda" / "events" / key / "b.json").write_bytes(encode_event(other))
    app.refresh_memory("tienda", key)
    with pytest.raises(BranchConflictError) as conflict:
        app.get_memory("tienda", key)
    assert conflict.value.tips == {"a", "b"}
    admin = app.list_memories("tienda")
    assert admin == app.list_memories("tienda", consistency=Consistency.CURRENT)
    assert admin[0].conflicted and admin[0].tips == ("a", "b")
    assert app.active_context("tienda") == ()
    assert app.get_memory("tienda", key, event_id="b").content == "Desde S/ 200."
    with pytest.raises(BranchConflictError):
        app.resolve_conflict("tienda", key, meta("c"), changes, tips=("a", "old"))
    with pytest.raises(InvalidEventError):
        app.resolve_conflict("tienda", key, meta("c"), {"content": "Parcial"}, tips=("a", "b"))
    with pytest.raises(ApprovalRequiredError):
        ContextDB(store, actor=Actor("ia", True)).resolve_conflict(
            "tienda", key, meta("c"), changes, tips=("a", "b")
        )
    chosen = app.resolve_conflict("tienda", key, meta("c"), changes, tips=("a", "b"))
    assert app.active_context("tienda") == (chosen.value,)
    assert app.get_memory("tienda", key).version == "c"
    assert index.status().conflicts == 0
    assert len(app.get_history("tienda", key)) == 4


def test_ordinary_queries_do_not_audit_all_projects(
    app: ContextDB, changes: dict[str, str], index: SQLiteProjection,
    store: FileStorage, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app.create_memory("tienda", "m", meta("e1"), changes)

    def unexpected(*args: object, **kwargs: object) -> None:
        pytest.fail("Se ejecutó una auditoría completa o una reconstrucción global")

    monkeypatch.setattr(store, "list_projects", unexpected)
    monkeypatch.setattr(index, "status", unexpected)
    monkeypatch.setattr(index, "rebuild", unexpected)
    assert app.get_memory("tienda", "m").version == "e1"
    assert app.list_memories("tienda")[0].version == "e1"
    assert app.active_context("tienda")[0].version == "e1"
