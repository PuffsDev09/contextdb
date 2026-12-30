"""Almacén local v1. Cada operación de escritura se serializa por proyecto."""

from math import isfinite
from pathlib import Path

from contextdb.domain.errors import DuplicateEventError, ValidationError
from contextdb.domain.history import append_event, ordered_history, rebuild_memory
from contextdb.domain.models import Memory, MemoryEvent, MemoryReference, Project, validate_id
from contextdb.ports.storage import (
    CorruptDataError,
    StorageConflictError,
    StorageNotFoundError,
)

from .codec import decode_event, decode_project, encode_event, encode_project
from .local import checked_path, project_lock, storage_errors, write_once


def _stored_id(value: str) -> str:
    try:
        validate_id(value)
    except ValidationError as error:
        raise CorruptDataError(f"Identificador inválido en el almacén: {value!r}.") from error
    return value


def _is_temporary(entry: Path) -> bool:
    return entry.name.startswith(".contextdb-") and entry.suffix == ".tmp" and entry.is_file()


class FileStorage:
    """Implementa ProjectStore, MemoryStore y SourceStore para una raíz local inyectada."""

    def __init__(self, root: Path, *, lock_timeout: float = 10.0) -> None:
        if not isfinite(lock_timeout) or lock_timeout < 0:
            raise ValueError("El plazo del bloqueo requiere un número finito no negativo.")
        self.root = Path(root).absolute()
        self.lock_timeout = lock_timeout

    def _path(self, *parts: str) -> Path:
        return checked_path(self.root, self.root.joinpath(*parts))

    def _entries(self, directory: Path, suffix: str = "") -> tuple[str, ...]:
        if not directory.exists():
            return ()
        result: list[str] = []
        for entry in directory.iterdir():
            checked_path(self.root, entry)
            if _is_temporary(entry):
                continue
            if suffix:
                if not entry.is_file() or entry.suffix != suffix:
                    raise CorruptDataError(f"Archivo inesperado: {entry.name}.")
                result.append(_stored_id(entry.stem))
            else:
                if not entry.is_dir():
                    raise CorruptDataError(f"Se esperaba un directorio: {entry.name}.")
                result.append(_stored_id(entry.name))
        return tuple(sorted(result))

    def _read_project(self, project_id: str) -> Project:
        validate_id(project_id)
        manifest = self._path("projects", project_id, "project.json")
        project = decode_project(manifest.read_bytes())
        if project.project_id != project_id:
            raise CorruptDataError("El manifiesto pertenece a otro proyecto.")
        return project

    def create_project(self, project: Project) -> Project:
        key = project.project_id
        with storage_errors(), project_lock(self.root, key, self.lock_timeout):
            manifest = self._path("projects", key, "project.json")
            if manifest.exists():
                existing = self._read_project(key)
                if project != existing:
                    raise StorageConflictError(f"El proyecto {key} ya tiene otro manifiesto.")
                return existing
            if manifest.parent.exists():
                for entry in manifest.parent.iterdir():
                    if not _is_temporary(checked_path(self.root, entry)):
                        raise CorruptDataError(f"El proyecto {key} contiene datos sin manifiesto.")
            write_once(self.root, manifest, encode_project(project))
            return project

    def get_project(self, project_id: str) -> Project:
        with storage_errors():
            return self._read_project(project_id)

    def list_projects(self) -> tuple[Project, ...]:
        with storage_errors():
            projects = self._entries(self._path("projects"))
            return tuple(self._read_project(key) for key in projects)

    def _read_event(self, reference: MemoryReference) -> MemoryEvent:
        path = self._path(
            "projects", reference.project_id, "events", reference.memory_id,
            f"{reference.event_id}.json",
        )
        event = decode_event(path.read_bytes())
        if event.reference != reference:
            raise CorruptDataError(f"Identidad de evento incompatible con su ubicación: {path}.")
        return event

    def get_event(self, reference: MemoryReference) -> MemoryEvent:
        with storage_errors():
            self._read_project(reference.project_id)
            return self._read_event(reference)

    def _events(
        self, project_id: str, memory_id: str, *, allow_empty: bool = False
    ) -> tuple[MemoryEvent, ...]:
        validate_id(memory_id)
        directory = self._path("projects", project_id, "events", memory_id)
        events = tuple(
            self._read_event(MemoryReference(project_id, memory_id, key))
            for key in self._entries(directory, ".json")
        )
        if not events and not allow_empty:
            raise StorageNotFoundError(f"Memoria ausente: {memory_id}.")
        return events

    def read_history(self, project_id: str, memory_id: str) -> tuple[MemoryEvent, ...]:
        with storage_errors():
            self._read_project(project_id)
            return ordered_history(self._events(project_id, memory_id))

    def get_memory(
        self, project_id: str, memory_id: str, *, event_id: str | None = None
    ) -> Memory:
        if event_id is not None:
            validate_id(event_id)
        with storage_errors():
            self._read_project(project_id)
            return rebuild_memory(self._events(project_id, memory_id), event_id=event_id)

    def list_memory_ids(self, project_id: str) -> tuple[str, ...]:
        with storage_errors():
            self._read_project(project_id)
            directory = self._path("projects", project_id, "events")
            return tuple(
                key for key in self._entries(directory)
                if self._entries(directory / key, ".json")
            )

    def append_event(
        self, event: MemoryEvent, *, expected_version: str | None = None
    ) -> Memory:
        key = event.project_id
        with storage_errors(), project_lock(self.root, key, self.lock_timeout):
            self._read_project(key)
            base = self._path("projects", key, "events")
            filename = f"{event.event_id}.json"
            for other in self._entries(base):
                if other == event.memory_id:
                    continue
                if checked_path(self.root, base / other / filename).exists():
                    raise DuplicateEventError(f"El ID {event.event_id} pertenece a otra memoria.")

            history = self._events(key, event.memory_id, allow_empty=True)
            state = append_event(history, event, expected_version=expected_version)
            if not any(previous.event_id == event.event_id for previous in history):
                write_once(self.root, base / event.memory_id / filename, encode_event(event))
            return state

    def _read_source(self, path: Path) -> str:
        try:
            return path.read_bytes().decode("utf-8")
        except UnicodeDecodeError as error:
            raise CorruptDataError(f"Markdown inválido en {path.name}.") from error

    def save_source(self, project_id: str, source_id: str, markdown: str) -> None:
        validate_id(project_id)
        validate_id(source_id)
        with storage_errors(), project_lock(self.root, project_id, self.lock_timeout):
            self._read_project(project_id)
            path = self._path("projects", project_id, "sources", f"{source_id}.md")
            if path.exists():
                if self._read_source(path) != markdown:
                    raise StorageConflictError(f"La fuente {source_id} ya tiene otro contenido.")
                return
            write_once(self.root, path, markdown.encode("utf-8"))

    def get_source(self, project_id: str, source_id: str) -> str:
        validate_id(source_id)
        with storage_errors():
            self._read_project(project_id)
            return self._read_source(self._path("projects", project_id, "sources", f"{source_id}.md"))

    def list_source_ids(self, project_id: str) -> tuple[str, ...]:
        with storage_errors():
            self._read_project(project_id)
            return self._entries(self._path("projects", project_id, "sources"), ".md")
