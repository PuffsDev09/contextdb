"""Ciclo de vida de la copia local y límites de transacción."""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from contextdb.adapters.storage.local import checked_path, project_lock
from contextdb.ports.projection import (
    ProjectionBusyError,
    ProjectionError,
    ProjectionState,
    ProjectionUnavailableError,
)
from contextdb.ports.storage import ProjectLockError, UnsafePathError

SCHEMA_VERSION = 1
SCHEMA = """
CREATE TABLE projection_metadata (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    schema_version INTEGER NOT NULL
) STRICT;

CREATE TABLE projects (
    project_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    language TEXT NOT NULL,
    schema_version INTEGER NOT NULL
) STRICT;

CREATE TABLE memories (
    project_id TEXT NOT NULL REFERENCES projects ON DELETE CASCADE,
    memory_id TEXT NOT NULL,
    version TEXT,
    conflicted INTEGER NOT NULL CHECK (conflicted IN (0, 1)),
    kind TEXT, level TEXT, status TEXT, content TEXT, summary TEXT,
    PRIMARY KEY (project_id, memory_id),
    FOREIGN KEY (project_id, memory_id, version)
        REFERENCES events(project_id, memory_id, event_id) DEFERRABLE INITIALLY DEFERRED,
    CHECK ((conflicted = 1 AND version IS NULL AND kind IS NULL AND level IS NULL
            AND status IS NULL AND content IS NULL AND summary IS NULL)
        OR (conflicted = 0 AND version IS NOT NULL AND kind IS NOT NULL AND level IS NOT NULL
            AND status IS NOT NULL AND content IS NOT NULL))
) STRICT;

CREATE TABLE events (
    project_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position >= 0),
    is_tip INTEGER NOT NULL CHECK (is_tip IN (0, 1)),
    op TEXT NOT NULL,
    at TEXT NOT NULL,
    author TEXT NOT NULL,
    source TEXT NOT NULL,
    digest TEXT NOT NULL,
    PRIMARY KEY (project_id, event_id),
    FOREIGN KEY (project_id, memory_id) REFERENCES memories ON DELETE CASCADE
) STRICT;

CREATE TABLE sources (
    project_id TEXT NOT NULL REFERENCES projects ON DELETE CASCADE,
    source_id TEXT NOT NULL,
    digest TEXT NOT NULL,
    PRIMARY KEY (project_id, source_id)
) STRICT;

CREATE UNIQUE INDEX events_by_memory ON events(project_id, memory_id, event_id);
CREATE UNIQUE INDEX events_by_position ON events(project_id, memory_id, position);
CREATE INDEX memories_by_kind ON memories(project_id, kind, memory_id);
CREATE INDEX memories_by_level ON memories(project_id, level, memory_id);
CREATE INDEX memories_by_status ON memories(project_id, status, memory_id);
CREATE INDEX active_context ON memories(project_id, kind, level, memory_id)
    WHERE status = 'active' AND conflicted = 0;
"""

_OBJECTS = {
    "projection_metadata", "projects", "memories", "events", "sources",
    "events_by_memory", "events_by_position", "memories_by_kind", "memories_by_level",
    "memories_by_status", "active_context",
}


@contextmanager
def _translate_errors() -> Iterator[None]:
    try:
        yield
    except ProjectLockError as error:
        raise ProjectionBusyError("Otra operación está actualizando el índice.") from error
    except sqlite3.Error as error:
        code = getattr(error, "sqlite_errorcode", 0) & 0xff
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise ProjectionBusyError("SQLite está ocupado.") from error
        if code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            raise ProjectionUnavailableError(ProjectionState.CORRUPT) from error
        raise ProjectionError(f"Error del índice local: {error}.") from error
    except OSError as error:
        raise ProjectionError(f"Error de acceso al índice: {error}.") from error


def _check_location(path: Path) -> None:
    try:
        checked_path(path.parent, path)
    except UnsafePathError as error:
        raise ProjectionError("Ruta insegura de la base local.") from error


def _verify(db: sqlite3.Connection, *, deep: bool = False) -> None:
    if not db.execute(
        "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='projection_metadata'"
    ).fetchone():
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if tables and not {"projects", "memories", "events", "sources"} <= tables:
            raise ProjectionError("La base contiene tablas ajenas a ContextDB. Elige otra ubicación.")
        raise ProjectionUnavailableError(ProjectionState.CORRUPT)
    if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        raise ProjectionUnavailableError(ProjectionState.INCOMPATIBLE)
    if deep:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ProjectionUnavailableError(ProjectionState.CORRUPT)
        objects = {row[0] for row in db.execute("SELECT name FROM sqlite_schema")}
        if not _OBJECTS <= objects or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ProjectionUnavailableError(ProjectionState.CORRUPT)
    row = db.execute("SELECT schema_version FROM projection_metadata WHERE singleton=1").fetchone()
    if not row:
        raise ProjectionUnavailableError(ProjectionState.CORRUPT)
    if row[0] != SCHEMA_VERSION:
        raise ProjectionUnavailableError(ProjectionState.INCOMPATIBLE)


class Database:
    def __init__(self, path: Path, storage_root: Path, timeout: float) -> None:
        self.path = path.absolute()
        self.timeout = timeout
        if self.path.resolve().is_relative_to(storage_root.resolve()):
            raise ValueError("La proyección debe quedar fuera de la raíz de datos persistentes.")
        if self.path.suffix.lower() not in {".sqlite", ".sqlite3", ".db"}:
            raise ValueError("Usa una base local con extensión .sqlite, .sqlite3 o .db.")

    @contextmanager
    def writer(self) -> Iterator[None]:
        # Un mismo bloqueo para los escritores incluso cuando se reemplaza una base dañada.
        with _translate_errors():
            _check_location(self.path)
            with project_lock(self.path.parent, self.path.name, self.timeout):
                yield

    @contextmanager
    def transaction(
        self, *, write: bool = False, deep: bool = False, new: Path | None = None
    ) -> Iterator[sqlite3.Connection]:
        path = new or self.path
        with _translate_errors():
            _check_location(path)
            if new is None and not path.exists():
                raise ProjectionUnavailableError(ProjectionState.MISSING)
            if new is None and path.stat().st_size == 0:
                raise ProjectionUnavailableError(ProjectionState.CORRUPT)
            for suffix in ("-journal", "-wal", "-shm"):
                _check_location(Path(f"{path}{suffix}"))
            mode = "rwc" if new else "rw" if write else "ro"
            uri = f"{path.as_uri()}?mode={mode}"
            with closing(sqlite3.connect(uri, uri=True, timeout=self.timeout)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys = ON")
                db.execute("PRAGMA trusted_schema = OFF")
                if new:
                    db.executescript(SCHEMA)
                    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                    db.execute("INSERT INTO projection_metadata VALUES (1, ?)", (SCHEMA_VERSION,))
                    db.commit()
                with db:
                    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                    _verify(db, deep=deep)
                    yield db

    @contextmanager
    def fresh(self) -> Iterator[sqlite3.Connection]:
        """Solo para una base ausente o irrecuperable, bajo el bloqueo de escritura."""
        with _translate_errors(), TemporaryDirectory(dir=self.path.parent) as directory:
            staged = Path(directory) / "build.sqlite"
            with self.transaction(new=staged, write=True) as db:
                yield db
                _verify(db, deep=True)
            for suffix in ("-journal", "-wal", "-shm"):
                if Path(f"{self.path}{suffix}").exists():
                    raise ProjectionBusyError("SQLite tiene archivos auxiliares pendientes.")
            os.replace(staged, self.path)
