"""Operaciones locales compartidas por los almacenes del proyecto."""

import errno
import os
import stat
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from contextdb.ports.storage import (
    ProjectLockError,
    StorageConflictError,
    StorageError,
    StorageNotFoundError,
    StoragePermissionError,
    UnsafePathError,
)

if os.name == "nt":
    import msvcrt
else:
    import fcntl


@contextmanager
def storage_errors() -> Iterator[None]:
    try:
        yield
    except FileNotFoundError as error:
        raise StorageNotFoundError(f"Recurso ausente: {error.filename}.") from error
    except PermissionError as error:
        raise StoragePermissionError(f"Acceso denegado: {error.filename}.") from error
    except FileExistsError as error:
        raise StorageConflictError(f"El destino ya existe: {error.filename}.") from error
    except OSError as error:
        raise StorageError(f"Error de almacenamiento local: {error}.") from error


def checked_path(root: Path, path: Path) -> Path:
    """Rechaza también enlaces rotos, uniones de Windows y archivos con varios nombres."""
    if not path.is_relative_to(root) or ".." in path.parts:
        raise UnsafePathError(f"Ruta fuera de la raíz: {path}.")
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            break
        attributes = getattr(info, "st_file_attributes", 0)
        if stat.S_ISLNK(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise UnsafePathError(f"Enlace o punto de redirección: {current}.")
        if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and current == path:
            return path
        if not stat.S_ISDIR(info.st_mode):
            raise UnsafePathError(f"Componente de ruta inseguro: {current}.")
    return path


@contextmanager
def project_lock(root: Path, project_id: str, timeout: float) -> Iterator[None]:
    # Mantener el mismo archivo evita que dos procesos bloqueen objetos distintos.
    directory = checked_path(root, root / ".locks")
    directory.mkdir(parents=True, exist_ok=True)
    path = checked_path(root, directory / f"{project_id}.lock")
    with path.open("a+b") as lock:
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                if error.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise
                if time.monotonic() >= deadline:
                    raise ProjectLockError(f"Proyecto ocupado: {project_id}.") from error
                time.sleep(0.025)
        # El cierre del descriptor libera el bloqueo incluso tras una excepción.
        yield


def _publish(temporary: Path, destination: Path) -> None:
    # En Windows rename falla si el destino existe. En POSIX link crea exclusivamente.
    if os.name == "nt":
        temporary.rename(destination)
    else:
        os.link(temporary, destination)


def write_once(root: Path, destination: Path, data: bytes) -> None:
    """Publica los bytes completos en el mismo directorio sin reemplazar archivos."""
    checked_path(root, destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    checked_path(root, destination)
    stream = tempfile.NamedTemporaryFile(
        dir=destination.parent, prefix=".contextdb-", suffix=".tmp", delete=False
    )
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        checked_path(root, destination)
        _publish(temporary, destination)
    finally:
        checked_path(root, temporary.parent)
        temporary.unlink(missing_ok=True)
