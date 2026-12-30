import ast
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, create_autospec

import pytest

from contextdb.application import (
    Actor, ApprovalRequiredError, ContextDB, EventMetadata, Indexing,
)
from contextdb.domain.errors import ValidationError, VersionConflictError
from contextdb.domain.history import append_event
from contextdb.domain.models import MemoryEvent, Project
from contextdb.ports.projection import (
    Projection, ProjectionBusyError, ProjectionError, ProjectionUnavailableError,
)
from contextdb.ports.storage import Storage, StorageError, StorageNotFoundError


@pytest.fixture
def doubles() -> tuple[Mock, Mock]:
    return create_autospec(Storage, instance=True), create_autospec(Projection, instance=True)


def test_application_only_imports_domain_ports_and_standard_library() -> None:
    import contextdb.application as application

    allowed = {"contextdb.domain", "contextdb.ports", "contextdb.application"}
    for file in Path(application.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level:
                assert node.level == 1
                continue
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module]
            else:
                continue
            for name in names:
                assert name.split(".")[0] in {
                    "collections", "dataclasses", "datetime", "enum", "itertools", "typing",
                } or ".".join(name.split(".")[:2]) in allowed


def test_storage_failure_does_not_touch_projection(
    doubles: tuple[Mock, Mock], sample_event: MemoryEvent
) -> None:
    store, index = doubles
    store.read_history.side_effect = StorageNotFoundError()
    store.append_event.side_effect = StorageError("disco ocupado")
    app = ContextDB(store, actor=Actor("usuario", False, True), projection=index)
    meta = EventMetadata(sample_event.event_id, sample_event.at, sample_event.source)
    with pytest.raises(StorageError, match="disco"):
        app.create_memory("tienda", sample_event.memory_id, meta, sample_event.changes)
    assert index.mock_calls == []


@pytest.mark.parametrize(
    ("error", "expected"),
    [(ProjectionBusyError(), Indexing.PENDING), (ProjectionError(), Indexing.FAILED)],
)
def test_commit_precedes_projection_and_reports_partial_success(
    doubles: tuple[Mock, Mock], sample_event: MemoryEvent,
    error: ProjectionError, expected: Indexing,
) -> None:
    store, index = doubles
    state = append_event([], sample_event)
    timeline = []
    store.read_history.return_value = ()

    def save(event: MemoryEvent, *, expected_version: str | None) -> object:
        assert event == sample_event and expected_version is None
        timeline.append("save")
        return state

    def fail(project_id: str, memory_id: str) -> None:
        timeline.append("project")
        raise error

    store.append_event.side_effect = save
    store.get_memory.return_value = state
    index.update_memory.side_effect = fail
    app = ContextDB(store, actor=Actor("usuario", False, True), projection=index)
    meta = EventMetadata(sample_event.event_id, sample_event.at, sample_event.source)
    result = app.create_memory("tienda", sample_event.memory_id, meta, sample_event.changes)
    assert result.persisted and result.needs_recovery
    assert result.value == state and result.indexing == expected and result.index_error is error
    assert timeline == ["save", "project"]
    assert app.get_memory("tienda", sample_event.memory_id) == state
    index.get_memory.assert_not_called()
    index.rebuild.assert_not_called()


def test_unconfigured_index_is_typed(doubles: tuple[Mock, Mock]) -> None:
    store, _ = doubles
    project = Project("tienda", "Tienda", "es")
    store.create_project.return_value = project
    app = ContextDB(store, actor=Actor("local", False))
    assert app.create_project(project).indexing is Indexing.PENDING
    with pytest.raises(ProjectionUnavailableError):
        app.projection_status()


def test_validation_and_version_before_storage(
    doubles: tuple[Mock, Mock], sample_event: MemoryEvent
) -> None:
    store, index = doubles
    app = ContextDB(store, actor=Actor("usuario", False, True), projection=index)
    store.read_history.return_value = (sample_event,)
    meta = EventMetadata("e2", sample_event.at, "prueba")
    with pytest.raises(ValidationError):
        app.update_memory("tienda", "envio-gratis", meta, {"content": "  "}, expected_version="evt-001")
    with pytest.raises(VersionConflictError) as conflict:
        app.update_memory("tienda", "envio-gratis", meta, {"content": "texto"}, expected_version="old")
    assert conflict.value.current == "evt-001"
    store.append_event.assert_not_called()
    assert not index.mock_calls


@pytest.mark.parametrize("actor", [Actor("administrador", True, True), Actor("usuario", False)])
def test_author_does_not_confer_approval(
    doubles: tuple[Mock, Mock], sample_event: MemoryEvent, actor: Actor
) -> None:
    store, index = doubles
    app = ContextDB(store, actor=actor, projection=index)
    proposal = replace(sample_event, changes={**sample_event.changes, "status": "proposed"})
    store.read_history.return_value = (proposal,)
    with pytest.raises(ApprovalRequiredError):
        app.update_memory(
            "tienda", proposal.memory_id, EventMetadata("e2", proposal.at, "usuario"),
            {"status": "active"}, expected_version=proposal.event_id, confirm=True,
        )
    store.append_event.assert_not_called()
    assert not index.mock_calls
