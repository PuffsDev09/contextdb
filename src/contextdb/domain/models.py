import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType

from .errors import InvalidEventError, UnsupportedSchemaError, ValidationError


class MemoryKind(StrEnum):
    INSTRUCTION = "instruction"
    PREFERENCE = "preference"
    DECISION = "decision"
    KNOWLEDGE = "knowledge"
    TASK = "task"
    ISSUE = "issue"
    PROGRESS = "progress"


class MemoryLevel(StrEnum):
    L0 = "L0"
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"


class MemoryStatus(StrEnum):
    PROPOSED = "proposed"
    ACTIVE = "active"
    DONE = "done"
    ARCHIVED = "archived"


class Operation(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    ARCHIVE = "archive"
    RESTORE = "restore"
    RESOLVE = "resolve"


def validate_id(value: str) -> None:
    # Solo validación léxica. La resolución de enlaces pertenece al adaptador.
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9-]{1,64}", value):
        raise ValidationError(f"Identificador inválido: {value!r}.")
    if re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", value):
        raise ValidationError(f"Nombre reservado en Windows: {value!r}.")


def _check_schema(schema_version: int) -> None:
    if type(schema_version) is not int or schema_version != 1:
        raise UnsupportedSchemaError(f"Esquema incompatible: {schema_version!r}. Se requiere v1.")


def _check_text(field: str, value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field} requiere texto no vacío.")


def _check_metadata(at: datetime, author: str, source: str) -> None:
    if not isinstance(at, datetime) or at.utcoffset() != timedelta(0):
        raise ValidationError("at requiere una fecha con zona horaria UTC.")
    _check_text("author", author)
    _check_text("source", source)


def _check_summary(value: object) -> None:
    if value is not None and not isinstance(value, str):
        raise ValidationError("summary debe ser texto o None.")


def _enum_value[T: StrEnum](enum_type: type[T], value: object) -> T:
    if isinstance(value, str):
        try:
            return enum_type(value)
        except ValueError:
            pass
    raise ValidationError(f"Valor inválido para {enum_type.__name__}: {value!r}.")


@dataclass(frozen=True, slots=True)
class Project:
    project_id: str
    name: str
    language: str
    schema_version: int = 1

    def __post_init__(self) -> None:
        _check_schema(self.schema_version)
        validate_id(self.project_id)
        _check_text("name", self.name)
        _check_text("language", self.language)


@dataclass(frozen=True, slots=True)
class MemoryReference:
    project_id: str
    memory_id: str
    event_id: str

    def __post_init__(self) -> None:
        validate_id(self.project_id)
        validate_id(self.memory_id)
        validate_id(self.event_id)


@dataclass(frozen=True, slots=True)
class Memory:
    reference: MemoryReference
    at: datetime
    author: str
    source: str
    kind: MemoryKind
    level: MemoryLevel
    status: MemoryStatus
    content: str
    summary: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.reference, MemoryReference):
            raise ValidationError("Se requiere una referencia de memoria.")
        _check_metadata(self.at, self.author, self.source)
        object.__setattr__(self, "kind", _enum_value(MemoryKind, self.kind))
        object.__setattr__(self, "level", _enum_value(MemoryLevel, self.level))
        object.__setattr__(self, "status", _enum_value(MemoryStatus, self.status))
        _check_text("content", self.content)
        _check_summary(self.summary)

    @property
    def version(self) -> str:
        return self.reference.event_id


_REQUIRED = {"kind", "level", "status", "content"}
_ENUMS = {"kind": MemoryKind, "level": MemoryLevel, "status": MemoryStatus}


def _validate_changes(op: Operation, changes: Mapping[str, str | None]) -> None:
    if changes.keys() - _REQUIRED - {"summary"}:
        raise InvalidEventError("changes contiene campos de estado desconocidos.")
    if op in (Operation.CREATE, Operation.RESOLVE) and not _REQUIRED <= changes.keys():
        raise InvalidEventError(f"{op} requiere el estado completo.")
    if op in (Operation.UPDATE, Operation.RESTORE) and not changes:
        raise InvalidEventError(f"{op} requiere campos para aplicar.")
    for field, enum_type in _ENUMS.items():
        if field in changes:
            _enum_value(enum_type, changes[field])
    if "content" in changes:
        _check_text("content", changes["content"])
    _check_summary(changes.get("summary"))
    if op == Operation.ARCHIVE and changes.get("status", "archived") != "archived":
        raise InvalidEventError("archive fija el estado en archived.")


@dataclass(frozen=True, slots=True, kw_only=True)
class MemoryEvent:
    schema_version: int
    project_id: str
    memory_id: str
    event_id: str
    parents: tuple[str, ...]
    op: Operation
    at: datetime
    author: str
    source: str
    changes: Mapping[str, str | None]

    def __post_init__(self) -> None:
        _check_schema(self.schema_version)
        validate_id(self.project_id)
        validate_id(self.memory_id)
        validate_id(self.event_id)
        _check_metadata(self.at, self.author, self.source)
        object.__setattr__(self, "op", _enum_value(Operation, self.op))
        if not isinstance(self.parents, (tuple, list)):
            raise InvalidEventError("parents debe ser una secuencia de identificadores.")
        parents = tuple(self.parents)
        for parent in parents:
            validate_id(parent)
        if self.event_id in parents or len(set(parents)) != len(parents):
            raise InvalidEventError("Padre propio o repetido.")
        if self.op == Operation.RESOLVE:
            if len(parents) < 2:
                raise InvalidEventError("resolve requiere al menos dos puntas.")
        elif len(parents) != (0 if self.op == Operation.CREATE else 1):
            raise InvalidEventError(f"Número de padres inválido para {self.op}.")
        if not isinstance(self.changes, Mapping):
            raise InvalidEventError("changes requiere un mapa de campos de estado.")
        changes = dict(self.changes)
        _validate_changes(self.op, changes)
        object.__setattr__(self, "parents", parents)
        object.__setattr__(self, "changes", MappingProxyType(changes))

    @property
    def reference(self) -> MemoryReference:
        return MemoryReference(self.project_id, self.memory_id, self.event_id)
