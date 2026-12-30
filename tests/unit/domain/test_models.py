from dataclasses import FrozenInstanceError, fields, replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from contextdb.domain.errors import InvalidEventError, UnsupportedSchemaError, ValidationError
from contextdb.domain.models import (
    MemoryEvent,
    MemoryKind,
    MemoryLevel,
    MemoryReference,
    MemoryStatus,
    Operation,
    Project,
    validate_id,
)


def test_project_and_reference() -> None:
    project = Project(project_id="tienda", name="Tienda de prueba", language="es")
    assert project.schema_version == 1
    reference = MemoryReference(project.project_id, "envio-gratis", "evt-001")
    assert reference.project_id == "tienda"
    assert reference.memory_id == "envio-gratis"
    assert reference.event_id == "evt-001"


def test_schema_vocabulary() -> None:
    assert set(MemoryKind) == {
        "instruction", "preference", "decision", "knowledge", "task", "issue", "progress"
    }
    assert set(MemoryLevel) == {"L0", "L1", "L2", "L3"}
    assert set(MemoryStatus) == {"proposed", "active", "done", "archived"}
    assert set(Operation) == {"create", "update", "archive", "restore", "resolve"}


@pytest.mark.parametrize("value", ["x", "a" * 64, "123", "c239fe70-0136-42dc-8ad5-5ef663b7f868"])
def test_valid_ids(value: str) -> None:
    validate_id(value)


@pytest.mark.parametrize(
    "value",
    [
        "", "a" * 65, "ABC", "á", "a_b", ".", "..", "../a", r"..\a", "a:b", "a ",
        "con", "prn", "aux", "nul", "com1", "com9", "lpt1", "lpt9", "a.txt", None, 1,
    ],
)
def test_unsafe_ids(value: object) -> None:
    with pytest.raises(ValidationError):
        validate_id(value)


@pytest.mark.parametrize("field", ["project_id", "memory_id", "event_id"])
def test_id_fields(created: MemoryEvent, field: str) -> None:
    with pytest.raises(ValidationError):
        replace(created, **{field: "con"})


@pytest.mark.parametrize("version", [0, 2, "1", True, 1.0, None])
def test_unknown_schema(created: MemoryEvent, version: object) -> None:
    with pytest.raises(UnsupportedSchemaError):
        replace(created, schema_version=version)
    with pytest.raises(UnsupportedSchemaError):
        Project("tienda", "Tienda", "es", version)


def test_event_requires_explicit_schema(created: MemoryEvent) -> None:
    values = {field.name: getattr(created, field.name) for field in fields(created)}
    del values["schema_version"]
    with pytest.raises(TypeError, match="schema_version"):
        MemoryEvent(**values)


@pytest.mark.parametrize("args", [("con", "Tienda", "es"), ("p", " ", "es"), ("p", "Tienda", "")])
def test_invalid_project(args: tuple[str, str, str]) -> None:
    with pytest.raises(ValidationError):
        Project(*args)


@pytest.mark.parametrize(
    "at",
    [datetime(2026, 12, 29), datetime(2026, 12, 29, tzinfo=timezone(timedelta(hours=-5))), None],
)
def test_only_utc(created: MemoryEvent, at: datetime | None) -> None:
    assert created.at.tzinfo == UTC
    with pytest.raises(ValidationError):
        replace(created, at=at)


@pytest.mark.parametrize(
    "fields",
    [
        {"author": " "}, {"source": ""}, {"source": None}, {"op": "delete"},
        {"changes": None}, {"parents": None}, {"parents": "abc"},
    ],
)
def test_invalid_event_fields(created: MemoryEvent, fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        replace(created, **fields)


@pytest.mark.parametrize("field", ["kind", "level", "status", "content"])
def test_required_state(created: MemoryEvent, field: str) -> None:
    changes = dict(created.changes)
    del changes[field]
    with pytest.raises(InvalidEventError):
        replace(created, changes=changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "note"}, {"level": "l0"}, {"level": "L4"}, {"status": "pending"},
        {"content": " \t"}, {"content": None}, {"summary": 42}, {"extra": "text"},
        {"project_id": "taller"}, {"content": 123},
    ],
)
def test_invalid_changes(created: MemoryEvent, changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        replace(created, changes={**created.changes, **changes})


@pytest.mark.parametrize(
    ("operation", "parents"),
    [
        (Operation.CREATE, ("a",)), (Operation.UPDATE, ()), (Operation.ARCHIVE, ("a", "b")),
        (Operation.RESTORE, ()), (Operation.RESOLVE, ("a",)), (Operation.RESOLVE, ("a", "a")),
        (Operation.UPDATE, ("evt-001",)), (Operation.UPDATE, ("../a",)),
    ],
)
def test_invalid_parents(created: MemoryEvent, operation: Operation, parents: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError):
        replace(created, op=operation, parents=parents)


def test_event_copies_its_inputs(updated: MemoryEvent) -> None:
    parents = ["evt-001"]
    changes = {"content": "Contenido original"}
    event = replace(updated, parents=parents, changes=changes)
    parents.clear()
    changes["content"] = "Cambio externo"
    assert event.parents == ("evt-001",)
    assert event.changes == {"content": "Contenido original"}
    with pytest.raises(FrozenInstanceError):
        event.author = "otra-persona"
    with pytest.raises(TypeError):
        event.changes["content"] = "Intento de cambio"
