"""Transferencia local v1. La raíz de intercambio se elige al construir el adaptador."""

from pathlib import Path
from tempfile import TemporaryDirectory

from contextdb.domain.errors import DuplicateEventError
from contextdb.domain.models import Project, validate_id
from contextdb.ports.storage import CorruptDataError, StorageConflictError, UnsafePathError

from .codec import decode_project
from .filesystem import FileStorage
from .local import checked_path, project_lock, storage_errors


def _copy_tree(source: Path, target: Path, *, importing: bool) -> None:
    """Copia exclusivamente el formato v1. Nunca sigue enlaces ni recorre árboles auxiliares."""
    manifest = checked_path(source, source / "project.json")
    raw = manifest.read_bytes()
    if decode_project(raw).project_id != source.name:
        raise CorruptDataError("El ID del manifiesto no coincide con el directorio.")
    if importing:
        for entry in source.iterdir():
            if entry.name not in {"project.json", "events", "sources"}:
                raise CorruptDataError(f"Entrada ajena al proyecto portable: {entry.name}.")

    target.mkdir(parents=True)
    (target / "project.json").write_bytes(raw)
    for name, extension in (("events", ".json"), ("sources", ".md")):
        folder = checked_path(source, source / name)
        if not folder.exists():
            continue
        if not folder.is_dir():
            raise CorruptDataError(f"Se esperaba un directorio: {name}.")
        directories = folder.iterdir() if name == "events" else (folder,)
        for directory in directories:
            checked_path(source, directory)
            if not directory.is_dir():
                raise CorruptDataError(f"Directorio inválido: {directory.name}.")
            if name == "events":
                validate_id(directory.name)
            for entry in directory.iterdir():
                checked_path(source, entry)
                if not importing and entry.suffix != extension:
                    continue
                if not entry.is_file() or entry.suffix != extension:
                    raise CorruptDataError(f"Archivo inesperado: {entry.name}.")
                validate_id(entry.stem)
                destination = target / entry.relative_to(source)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with destination.open("xb") as stream:
                    stream.write(entry.read_bytes())


def _validate_staged(store: FileStorage, project_id: str) -> Project:
    project = store.get_project(project_id)
    seen: set[str] = set()
    for memory_id in store.list_memory_ids(project_id):
        for event in store.read_history(project_id, memory_id):
            if event.event_id in seen:
                raise DuplicateEventError(f"Evento duplicado en el proyecto: {event.event_id}.")
            seen.add(event.event_id)
    for source_id in store.list_source_ids(project_id):
        store.get_source(project_id, source_id)
    return project


class DirectoryTransfer:
    """Intercambia projects/<id> entre dos raíces independientes, sin copiar .locks."""

    def __init__(self, store: FileStorage, exchange_root: Path) -> None:
        self._store = store
        self._exchange = Path(exchange_root).absolute()
        data = store.root.resolve()
        exchange = self._exchange.resolve()
        if data.is_relative_to(exchange) or exchange.is_relative_to(data):
            raise UnsafePathError("Las raíces de intercambio y almacenamiento deben estar separadas.")

    def export_project(self, project_id: str) -> Project:
        return self._transfer(project_id, importing=False)

    def import_project(self, project_id: str) -> Project:
        return self._transfer(project_id, importing=True)

    def _transfer(self, project_id: str, *, importing: bool) -> Project:
        validate_id(project_id)
        source, target = self._exchange, self._store.root
        if not importing:
            source, target = target, source
        relative = Path("projects") / project_id
        # Importar comparte el bloqueo del escritor. Exportar protege la lectura del proyecto.
        with storage_errors(), project_lock(self._store.root, project_id, self._store.lock_timeout):
            original = checked_path(source, source / relative)
            destination = checked_path(target, target / relative)
            if destination.exists():
                raise StorageConflictError(f"El destino ya contiene el proyecto {project_id}.")
            target.mkdir(parents=True, exist_ok=True)
            # Fuera de projects/ para que list_projects nunca encuentre una copia parcial.
            with TemporaryDirectory(dir=target, prefix=".contextdb-") as directory:
                stage = Path(directory)
                _copy_tree(original, stage / relative, importing=importing)
                project = _validate_staged(FileStorage(stage), project_id)
                checked_path(target, destination).parent.mkdir(parents=True, exist_ok=True)
                if checked_path(target, destination).exists():
                    raise StorageConflictError(f"El destino ya contiene el proyecto {project_id}.")
                (stage / relative).rename(destination)
                return project
