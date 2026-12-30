"""Casos de uso compartidos por clientes locales. Los textos se devuelven como datos."""

from collections.abc import Mapping
from dataclasses import replace

from contextdb.domain.errors import (
    BranchConflictError, DomainError, ValidationError,
)
from contextdb.domain.history import append_event, rebuild_memory
from contextdb.domain.models import (
    Memory, MemoryEvent, MemoryKind, MemoryReference, MemoryStatus, Operation, Project, validate_id,
)
from contextdb.ports.projection import (
    IndexedMemory, MemoryQuery, Projection, ProjectionBusyError, ProjectionError,
    ProjectionState, ProjectionStatus, ProjectionUnavailableError,
)
from contextdb.ports.storage import (
    ProjectTransfer, Storage, StorageError, StorageNotFoundError,
)

from .contracts import (
    Actor, ApprovalRequiredError, Consistency, EventMetadata, Indexing, WriteResult,
)
from .queries import original_page

type Changes = Mapping[str, str | None]
_PROTECTED = {MemoryKind.INSTRUCTION, MemoryKind.DECISION}


class ContextDB:
    """Una instancia por identidad de confianza. Los errores previos al guardado se propagan."""

    def __init__(
        self, store: Storage, *, actor: Actor, projection: Projection | None = None,
        transfer: ProjectTransfer | None = None,
    ) -> None:
        self._store = store
        self._actor = actor
        self._projection = projection
        self._transfer = transfer
        # Una escritura pendiente deshabilita la lectura eventual del proyecto en esta sesión.
        self._pending: dict[str, set[str | None]] = {}
        self._stale = False

    def _index(self) -> Projection:
        if self._projection is None:
            raise ProjectionUnavailableError(ProjectionState.MISSING)
        return self._projection

    def _after_save[T](
        self, project_id: str, value: T, memory_id: str | None = None
    ) -> WriteResult[T]:
        try:
            if memory_id is None:
                self._index().index_project(project_id)
            else:
                self._index().update_memory(project_id, memory_id)
        except (ProjectionError, StorageError, DomainError) as error:
            self._pending.setdefault(project_id, set()).add(memory_id)
            pending = isinstance(error, (ProjectionBusyError, ProjectionUnavailableError))
            return WriteResult(value, Indexing.PENDING if pending else Indexing.FAILED, error)
        if memory_id is None:
            self._pending.pop(project_id, None)
        else:
            self._refreshed(project_id, memory_id)
        return WriteResult(value, Indexing.INDEXED)

    def _refreshed(self, project_id: str, memory_id: str) -> None:
        if pending := self._pending.get(project_id):
            pending.discard(memory_id)

    def create_project(self, project: Project) -> WriteResult[Project]:
        if not isinstance(project, Project):
            raise ValidationError("Se requiere un proyecto válido.")
        saved = self._store.create_project(project)
        return self._after_save(saved.project_id, saved)

    def get_project(self, project_id: str) -> Project:
        return self._store.get_project(project_id)

    def list_projects(self) -> tuple[Project, ...]:
        return self._store.list_projects()

    def _exchange(self) -> ProjectTransfer:
        if self._transfer is None:
            raise StorageError("Se necesita un puerto de intercambio autorizado.")
        return self._transfer

    def export_project(self, project_id: str) -> Project:
        validate_id(project_id)
        return self._exchange().export_project(project_id)

    def import_project(self, project_id: str) -> WriteResult[Project]:
        validate_id(project_id)
        # El manifiesto v1 no autentica autores ni aprobaciones históricas.
        self._actor.require_confirmation()
        saved = self._exchange().import_project(project_id)
        return self._after_save(saved.project_id, saved)

    def save_source(self, project_id: str, source_id: str, markdown: str) -> WriteResult[str]:
        validate_id(project_id)
        validate_id(source_id)
        if not isinstance(markdown, str):
            raise ValidationError("La fuente Markdown requiere texto.")
        self._store.save_source(project_id, source_id, markdown)
        return self._after_save(project_id, source_id)

    def get_source(self, project_id: str, source_id: str) -> str:
        return self._store.get_source(project_id, source_id)

    def list_sources(self, project_id: str) -> tuple[str, ...]:
        return self._store.list_source_ids(project_id)

    def _write(
        self, project_id: str, memory_id: str, metadata: EventMetadata, op: Operation,
        changes: Changes, *, parents: tuple[str, ...] = (), confirm: bool = False,
    ) -> WriteResult[Memory]:
        if not isinstance(metadata, EventMetadata) or not isinstance(changes, Mapping):
            raise ValidationError("Se requieren metadatos y un mapa de cambios.")
        event = MemoryEvent(
            schema_version=1, project_id=project_id, memory_id=memory_id,
            event_id=metadata.event_id, at=metadata.at, author=self._actor.author,
            source=metadata.source, op=op, parents=parents, changes=changes,
        )
        expected = parents[0] if len(parents) == 1 else None
        try:
            history = self._store.read_history(project_id, memory_id)
        except StorageNotFoundError:
            if op != Operation.CREATE:
                raise
            history = ()

        # La validación previa permite autorizar el resultado efectivo de los cambios parciales.
        # El almacén repite el control de versión bajo bloqueo y decide los reintentos.
        candidate = append_event(history, event, expected_version=expected)
        self._authorize(event, candidate, history, confirm)
        saved = self._store.append_event(event, expected_version=expected)
        return self._after_save(project_id, saved, memory_id)

    def _authorize(
        self, event: MemoryEvent, candidate: Memory, history: tuple[MemoryEvent, ...], confirm: bool
    ) -> None:
        if event.op == Operation.RESOLVE:
            self._actor.require_confirmation()
            return
        prior = rebuild_memory(history, event_id=event.parents[0]) if event.parents else None
        # También protegemos la regla anterior ante un cambio de tipo o un archivo lógico.
        was_protected = prior is not None and prior.kind in _PROTECTED
        if prior and was_protected and prior.status == MemoryStatus.ACTIVE:
            self._actor.require_confirmation()
        elif candidate.status == MemoryStatus.ACTIVE and (was_protected or candidate.kind in _PROTECTED):
            self._actor.require_confirmation()
            if prior and prior.status == MemoryStatus.PROPOSED and confirm is not True:
                raise ApprovalRequiredError("Confirma expresamente la propuesta antes de activarla.")

    def create_memory(
        self, project_id: str, memory_id: str, metadata: EventMetadata, changes: Changes
    ) -> WriteResult[Memory]:
        return self._write(project_id, memory_id, metadata, Operation.CREATE, changes)

    def update_memory(
        self, project_id: str, memory_id: str, metadata: EventMetadata, changes: Changes,
        *, expected_version: str, confirm: bool = False,
    ) -> WriteResult[Memory]:
        return self._write(
            project_id, memory_id, metadata, Operation.UPDATE, changes,
            parents=(expected_version,), confirm=confirm,
        )

    def archive_memory(
        self, project_id: str, memory_id: str, metadata: EventMetadata, *, expected_version: str
    ) -> WriteResult[Memory]:
        return self._write(
            project_id, memory_id, metadata, Operation.ARCHIVE, {}, parents=(expected_version,)
        )

    def restore_memory(
        self, project_id: str, memory_id: str, metadata: EventMetadata, changes: Changes,
        *, expected_version: str, confirm: bool = False,
    ) -> WriteResult[Memory]:
        return self._write(
            project_id, memory_id, metadata, Operation.RESTORE, changes,
            parents=(expected_version,), confirm=confirm,
        )

    def resolve_conflict(
        self, project_id: str, memory_id: str, metadata: EventMetadata, changes: Changes,
        *, tips: tuple[str, ...],
    ) -> WriteResult[Memory]:
        """Elegir un estado completo y todas las puntas constituye la confirmación explícita."""
        return self._write(project_id, memory_id, metadata, Operation.RESOLVE, changes, parents=tips)

    def get_history(self, project_id: str, memory_id: str) -> tuple[MemoryEvent, ...]:
        return self._store.read_history(project_id, memory_id)

    def get_memory(
        self, project_id: str, memory_id: str, *, event_id: str | None = None,
        consistency: Consistency = Consistency.ORDINARY,
    ) -> Memory:
        """Valida solo este registro frente al original. Las versiones históricas usan el almacén."""
        validate_id(project_id)
        validate_id(memory_id)
        if event_id is not None:
            self._store.get_event(MemoryReference(project_id, memory_id, event_id))
        elif self._can_query(project_id, consistency):
            try:
                index = self._index()
                row = index.get_memory(project_id, memory_id)
                if row is None:
                    return self._store.get_memory(project_id, memory_id)
                if not index.is_stale(project_id, memory_id):
                    if row.memory is None:
                        raise BranchConflictError(frozenset(row.tips))
                    return row.memory
                self._pending.setdefault(project_id, set()).add(memory_id)
            except ProjectionError:
                pass
        return self._store.get_memory(project_id, memory_id, event_id=event_id)

    def _can_query(self, project_id: str, consistency: Consistency) -> bool:
        return (
            consistency == Consistency.ORDINARY and self._projection is not None
            and not self._pending.get(project_id) and not self._stale
        )

    def list_memories(
        self, project_id: str, query: MemoryQuery = MemoryQuery(), *,
        consistency: Consistency = Consistency.ORDINARY,
    ) -> tuple[IndexedMemory, ...]:
        """Administración paginada. Para cambios externos aún no auditados usar CURRENT."""
        self._store.get_project(project_id)
        if not query.active_only and self._can_query(project_id, consistency):
            try:
                return self._index().list_memories(project_id, query)
            except ProjectionError:
                pass
        return original_page(self._store, project_id, query)

    def active_context(
        self, project_id: str, query: MemoryQuery = MemoryQuery()
    ) -> tuple[Memory, ...]:
        """Solo versiones activas verificadas en los originales, sin ejecutar su contenido."""
        rows = self.list_memories(
            project_id, replace(query, active_only=True), consistency=Consistency.CURRENT
        )
        return tuple(row.memory for row in rows if row.memory is not None)

    def _remember(self, status: ProjectionStatus) -> ProjectionStatus:
        self._stale = status.state != ProjectionState.CURRENT
        if not self._stale:
            self._pending.clear()
        return status

    def initialize_projection(self) -> ProjectionStatus:
        """Ejecutar al abrir el almacén para detectar cambios de otras sesiones y reinicios."""
        return self._remember(self._index().initialize())

    def projection_status(self) -> ProjectionStatus:
        return self._remember(self._index().status())

    def rebuild_projection(self) -> ProjectionStatus:
        self._index().rebuild()
        return self.projection_status()

    def refresh_memory(self, project_id: str, memory_id: str) -> None:
        self._index().update_memory(project_id, memory_id)
        self._refreshed(project_id, memory_id)

    def recover_projection(self) -> ProjectionStatus:
        """Repara cambios localizables. Para manifiestos o fuentes restantes reconstruye."""
        report = self.projection_status()
        if report.state == ProjectionState.CURRENT:
            return report
        if report.state == ProjectionState.STALE:
            projects = {project.project_id for project in self._store.list_projects()}
            for change in report.changes:
                if change.project_id in projects:
                    self.refresh_memory(change.project_id, change.memory_id)
            if report.changes:
                report = self.projection_status()
                if report.state == ProjectionState.CURRENT:
                    return report
        return self.rebuild_projection()
