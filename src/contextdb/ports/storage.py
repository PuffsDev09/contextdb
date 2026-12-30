"""Contratos de persistencia. Los conflictos de escritura conservan los errores del dominio."""

from typing import Protocol

from contextdb.domain.models import Memory, MemoryEvent, MemoryReference, Project


class StorageError(Exception):
    """Fallo de persistencia."""


class StoragePermissionError(StorageError):
    """Acceso denegado por el sistema de almacenamiento."""


class StorageNotFoundError(StorageError):
    """El recurso solicitado no existe."""


class StorageConflictError(StorageError):
    """El identificador ya tiene otro contenido inmutable."""


class CorruptDataError(StorageError):
    """Los datos guardados incumplen el formato o su identidad."""


class UnsafePathError(StorageError):
    """La ubicación solicitada rompe el aislamiento de los datos."""


class ProjectLockError(StorageError):
    """No se pudo adquirir el bloqueo dentro del plazo."""


class ProjectStore(Protocol):
    def create_project(self, project: Project) -> Project:
        """Admite reintentos idénticos y preserva el manifiesto existente."""
        ...

    def get_project(self, project_id: str) -> Project: ...

    def list_projects(self) -> tuple[Project, ...]: ...


class MemoryStore(Protocol):
    def append_event(
        self, event: MemoryEvent, *, expected_version: str | None = None
    ) -> Memory:
        """Valida y guarda una versión. Para resolve se usan todas las puntas en parents."""
        ...

    def get_event(self, reference: MemoryReference) -> MemoryEvent: ...

    def read_history(self, project_id: str, memory_id: str) -> tuple[MemoryEvent, ...]:
        """Devuelve los padres antes que sus descendientes, incluidas las ramas en conflicto."""
        ...

    def list_memory_ids(self, project_id: str) -> tuple[str, ...]: ...

    def get_memory(
        self, project_id: str, memory_id: str, *, event_id: str | None = None
    ) -> Memory:
        """Reconstruye la versión indicada o la vigente, incluyendo el estado de archivo."""
        ...


class SourceStore(Protocol):
    def save_source(self, project_id: str, source_id: str, markdown: str) -> None:
        """Una fuente existente solo admite reintentos con contenido idéntico."""
        ...

    def get_source(self, project_id: str, source_id: str) -> str: ...

    def list_source_ids(self, project_id: str) -> tuple[str, ...]: ...


class Storage(ProjectStore, MemoryStore, SourceStore, Protocol):
    """Los tres almacenes de una misma raíz lógica de datos."""


class ProjectTransfer(Protocol):
    """El adaptador delimita el intercambio. El cliente solo selecciona el ID.

    Conservar también las ramas en conflicto y los bytes originales. Una importación
    valida el conjunto completo antes de publicarlo y rechaza destinos existentes.
    """

    def export_project(self, project_id: str) -> Project: ...

    def import_project(self, project_id: str) -> Project: ...
