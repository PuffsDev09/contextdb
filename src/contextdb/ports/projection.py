"""Contrato de lectura derivada. La versión esperada de escritura se valida en MemoryStore."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from contextdb.domain.models import (
    Memory,
    MemoryKind,
    MemoryLevel,
    MemoryReference,
    MemoryStatus,
    Project,
)


class ProjectionError(Exception):
    """Fallo del índice local, independiente de los errores de la fuente de verdad."""


class ProjectionBusyError(ProjectionError):
    """Se agotó el plazo de espera de otro acceso al índice."""


class ProjectionState(StrEnum):
    MISSING = "missing"
    CORRUPT = "corrupt"
    INCOMPATIBLE = "incompatible"
    STALE = "stale"
    CURRENT = "current"


class ProjectionUnavailableError(ProjectionError):
    def __init__(self, state: ProjectionState) -> None:
        self.state = state
        super().__init__(f"Proyección {state.value}. Se requiere reconstrucción.")


@dataclass(frozen=True, slots=True)
class MemoryChange:
    """Tres listas vacías indican una discrepancia solo en los valores proyectados."""

    project_id: str
    memory_id: str
    added: tuple[str, ...]
    removed: tuple[str, ...]
    modified: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ProjectionStatus:
    state: ProjectionState
    schema_version: int | None = None
    projects: int = 0
    memories: int = 0
    events: int = 0
    sources: int = 0
    conflicts: int = 0
    changes: tuple[MemoryChange, ...] = ()


@dataclass(frozen=True, slots=True)
class IndexedMemory:
    """Un conflicto conserva sus puntas y carece de estado elegido."""

    project_id: str
    memory_id: str
    memory: Memory | None
    tips: tuple[str, ...]

    @property
    def conflicted(self) -> bool:
        return self.memory is None

    @property
    def version(self) -> str | None:
        return self.memory.version if self.memory else None


@dataclass(frozen=True, slots=True)
class SourceReference:
    project_id: str
    source_id: str
    digest: str


@dataclass(frozen=True, slots=True, kw_only=True)
class MemoryQuery:
    """Orden ascendente por ID. El modo administrativo incluye estados no activos."""

    kind: MemoryKind | None = None
    level: MemoryLevel | None = None
    status: MemoryStatus | None = None
    active_only: bool = False
    limit: int = 100
    offset: int = 0

    def __post_init__(self) -> None:
        if type(self.limit) is not int or not 1 <= self.limit < 2**63:
            raise ValueError("limit debe ser un entero positivo de 64 bits.")
        if type(self.offset) is not int or not 0 <= self.offset < 2**63:
            raise ValueError("offset debe ser un entero no negativo de 64 bits.")
        if type(self.active_only) is not bool:
            raise ValueError("active_only debe ser booleano.")


class Projection(Protocol):
    def initialize(self) -> ProjectionStatus:
        """Crea el esquema vacío si falta y comprueba diferencias al iniciar."""
        ...

    def index_project(self, project_id: str) -> None:
        """Sincroniza el manifiesto, las memorias y las fuentes de un proyecto."""
        ...

    def update_memory(self, project_id: str, memory_id: str) -> None:
        """Relee únicamente el manifiesto y el historial indicado."""
        ...

    def list_projects(self) -> tuple[Project, ...]: ...

    def get_memory(self, project_id: str, memory_id: str) -> IndexedMemory | None: ...

    def list_memories(
        self, project_id: str, query: MemoryQuery = MemoryQuery()
    ) -> tuple[IndexedMemory, ...]: ...

    def indexed_version(self, project_id: str, memory_id: str) -> str | None: ...

    def list_events(self, project_id: str, memory_id: str) -> tuple[MemoryReference, ...]: ...

    def list_sources(self, project_id: str) -> tuple[SourceReference, ...]: ...

    def is_stale(self, project_id: str, memory_id: str) -> bool: ...

    def status(self) -> ProjectionStatus:
        """Auditoría explícita de integridad y comparación completa con los originales."""
        ...

    def rebuild(self) -> None:
        """Verifica el resultado contra los originales antes de publicar una reconstrucción."""
        ...
