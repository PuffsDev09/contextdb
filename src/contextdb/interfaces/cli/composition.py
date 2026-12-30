"""Composición local para un proceso. Las consultas ordinarias no llaman a status()."""

import os
import platform
import sys
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from contextdb.adapters.storage import DirectoryTransfer, FileStorage
from contextdb.adapters.storage.local import checked_path, project_lock, storage_errors, write_once
from contextdb.application import Actor, ContextDB, WriteResult
from contextdb.config.local import ConfigError, Settings
from contextdb.ports.projection import Projection, ProjectionError, ProjectionState, ProjectionStatus
from contextdb.ports.storage import StorageError


def local_actor(settings: Settings) -> Actor:
    # Capacidad local delegada por el sistema operativo. El nombre es solo atribución.
    human = sys.stdin is not None and sys.stdin.isatty()
    can_confirm = False
    if human:
        try:
            with settings.file.open("r+b"):
                can_confirm = True
        except OSError:
            pass
    return Actor("local-console" if human else "local-process", is_ai=not human, can_confirm=can_confirm)


def _stamp(settings: Settings) -> bytes | None:
    path = checked_path(settings.sqlite_path.parent, settings.sqlite_path)
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not info.st_size:
        return None
    identity = (str(settings.memory_root), str(path), info.st_ino, info.st_size, info.st_mtime_ns)
    return sha256(repr(identity).encode()).hexdigest().encode("ascii")


@dataclass(slots=True)
class Session:
    settings: Settings
    app: ContextDB
    actor: Actor
    index: Projection | None

    def _marker(self) -> Path:
        return checked_path(self.settings.home, self.settings.home / "projection.ready")

    def verified(self) -> bool:
        try:
            marker = self._marker()
            return marker.is_file() and marker.read_bytes() == _stamp(self.settings)
        except (OSError, StorageError):
            return False

    def run_write[T](self, action: Callable[[], T], *, audit: bool = False) -> T:
        """Retirar la marca antes de persistir cubre también la terminación abrupta del proceso."""
        home = self.settings.home
        with storage_errors(), project_lock(home, "cli-session", 10.0):
            trusted = self.verified()
            marker = self._marker()
            marker.unlink(missing_ok=True)
            result = action()
            if audit:
                trusted = isinstance(result, ProjectionStatus) and result.state == ProjectionState.CURRENT
            if isinstance(result, WriteResult) and result.needs_recovery:
                trusted = False
            if trusted:
                try:
                    if stamp := _stamp(self.settings):
                        write_once(home, marker, stamp)
                except (OSError, StorageError):
                    # La ausencia del certificado obliga a leer desde originales.
                    pass
            return result


def compose(settings: Settings, *, transfer: bool = False) -> Session:
    store = FileStorage(settings.memory_root)
    actor = local_actor(settings)
    try:
        from contextdb.adapters.projection import SQLiteProjection
    except ImportError as error:
        if error.name not in ("sqlite3", "_sqlite3"):
            raise
        projection = None
    else:
        projection = SQLiteProjection(settings.sqlite_path, store, timeout=1.0)
    exchange = DirectoryTransfer(store, settings.exchange_root) if transfer else None
    return Session(settings, ContextDB(store, actor=actor, projection=projection, transfer=exchange),
                   actor, projection)


def diagnose(settings: Settings | None, version: str, issue: str | None = None) -> dict[str, object]:
    """Solo lectura. La verificación profunda requiere index status."""
    checks: dict[str, object] = {
        "python": platform.python_version(), "python_supported": sys.version_info >= (3, 12),
        "contextdb": version, "configuration": issue or "ok",
    }
    try:
        import sqlite3
        checks["sqlite"] = sqlite3.sqlite_version
    except ImportError:
        checks["sqlite"] = None
    if settings is None:
        return checks
    if not settings.file.is_file():
        checks["configuration"] = "Falta config.toml. Ejecuta contextdb init."
    directories = {
        "home": settings.home, "projects": settings.memory_root / "projects",
        "exchange": settings.exchange_root / "projects", "index": settings.sqlite_path.parent,
    }
    checks["directories"] = {
        key: {"path": str(path), "exists": path.is_dir(), "readable": os.access(path, os.R_OK),
              "writable": os.access(path, os.W_OK)}
        for key, path in directories.items()
    }
    session = compose(settings)
    try:
        checks["projects"] = len(session.app.list_projects())
        checks["storage"] = "ok" if directories["projects"].is_dir() else "missing"
    except (StorageError, ValueError) as error:
        checks["storage"] = str(error)
    try:
        if session.index is None:
            checks["projection"] = "unavailable"
        else:
            checks["indexed_projects"] = len(session.index.list_projects())
            checks["projection"] = "verified" if session.verified() else "unverified"
    except ProjectionError as error:
        checks["projection"] = str(error)
    return checks
