"""Proyección local. Las consultas ordinarias solo leen la base derivada."""

import sqlite3
from datetime import datetime
from math import isfinite
from pathlib import Path

from contextdb.domain.errors import ValidationError
from contextdb.domain.models import (
    Memory, MemoryReference, MemoryStatus, Project, validate_id,
)
from contextdb.ports.projection import (
    IndexedMemory,
    MemoryQuery,
    ProjectionError,
    ProjectionState,
    ProjectionStatus,
    ProjectionUnavailableError,
    SourceReference,
)

from .database import Database, SCHEMA_VERSION
from .indexing import OriginalStore, audit, compare, put_memory, put_project, read_target, sync_project


_SELECT = """
SELECT m.*, e.at, e.author, e.source
FROM memories AS m LEFT JOIN events AS e
ON e.project_id=m.project_id AND e.event_id=m.version
"""


def _record(db: sqlite3.Connection, row: sqlite3.Row) -> IndexedMemory:
    key = row["project_id"]
    memory_id = row["memory_id"]
    if row["conflicted"]:
        tips = db.execute(
            """SELECT event_id FROM events
               WHERE project_id=? AND memory_id=? AND is_tip=1 ORDER BY event_id""",
            (key, memory_id),
        )
        return IndexedMemory(key, memory_id, None, tuple(tip[0] for tip in tips))
    try:
        memory = Memory(
            reference=MemoryReference(key, memory_id, row["version"]),
            at=datetime.fromisoformat(row["at"]),
            author=row["author"],
            source=row["source"],
            kind=row["kind"],
            level=row["level"],
            status=row["status"],
            content=row["content"],
            summary=row["summary"],
        )
    except (ValueError, TypeError, ValidationError) as error:
        raise ProjectionUnavailableError(ProjectionState.CORRUPT) from error
    return IndexedMemory(key, memory_id, memory, (memory.version,))


class SQLiteProjection:
    """Usa una base dedicada, independiente de los archivos que recibe por los puertos."""

    def __init__(self, path: Path, store: OriginalStore, *, timeout: float = 10.0) -> None:
        if not isfinite(timeout) or timeout < 0:
            raise ValueError("El plazo del bloqueo debe ser finito y no negativo.")
        self._database = Database(Path(path), store.root, timeout)
        self._store = store

    def initialize(self) -> ProjectionStatus:
        with self._database.writer():
            if not self._database.path.exists():
                with self._database.fresh():
                    pass
        return self.status()

    def index_project(self, project_id: str) -> None:
        with self._database.writer(), self._database.transaction(write=True) as db:
            sync_project(db, self._store, self._store.get_project(project_id))

    def update_memory(self, project_id: str, memory_id: str) -> None:
        validate_id(memory_id)
        with self._database.writer(), self._database.transaction(write=True) as db:
            project = self._store.get_project(project_id)
            history = read_target(self._store, project_id, memory_id)
            put_project(db, project)
            put_memory(db, project_id, memory_id, history)

    def list_projects(self) -> tuple[Project, ...]:
        with self._database.transaction() as db:
            rows = db.execute(
                "SELECT project_id, name, language, schema_version FROM projects ORDER BY project_id"
            )
            try:
                return tuple(Project(*row) for row in rows)
            except ValidationError as error:
                raise ProjectionUnavailableError(ProjectionState.CORRUPT) from error

    def get_memory(self, project_id: str, memory_id: str) -> IndexedMemory | None:
        with self._database.transaction() as db:
            row = db.execute(
                _SELECT + " WHERE m.project_id=? AND m.memory_id=?", (project_id, memory_id)
            ).fetchone()
            return _record(db, row) if row else None

    def list_memories(
        self, project_id: str, query: MemoryQuery = MemoryQuery()
    ) -> tuple[IndexedMemory, ...]:
        clauses = ["m.project_id=?"]
        values: list[str | int] = [project_id]
        for column, value in (("kind", query.kind), ("level", query.level), ("status", query.status)):
            if value is not None:
                clauses.append(f"m.{column}=?")
                values.append(value)
        if query.active_only:
            clauses.extend(("m.status=?", "m.conflicted=0"))
            values.append(MemoryStatus.ACTIVE)
        sql = _SELECT + " WHERE " + " AND ".join(clauses) + " ORDER BY m.memory_id LIMIT ? OFFSET ?"
        with self._database.transaction() as db:
            rows = db.execute(sql, (*values, query.limit, query.offset))
            return tuple(_record(db, row) for row in rows)

    def indexed_version(self, project_id: str, memory_id: str) -> str | None:
        with self._database.transaction() as db:
            row = db.execute(
                "SELECT version FROM memories WHERE project_id=? AND memory_id=?",
                (project_id, memory_id),
            ).fetchone()
            return row[0] if row else None

    def list_events(self, project_id: str, memory_id: str) -> tuple[MemoryReference, ...]:
        with self._database.transaction() as db:
            rows = db.execute(
                """SELECT project_id, memory_id, event_id FROM events
                   WHERE project_id=? AND memory_id=? ORDER BY position""", (project_id, memory_id)
            )
            return tuple(MemoryReference(*row) for row in rows)

    def list_sources(self, project_id: str) -> tuple[SourceReference, ...]:
        with self._database.transaction() as db:
            rows = db.execute(
                "SELECT project_id, source_id, digest FROM sources WHERE project_id=? ORDER BY source_id",
                (project_id,),
            )
            return tuple(SourceReference(*row) for row in rows)

    def is_stale(self, project_id: str, memory_id: str) -> bool:
        validate_id(memory_id)
        with self._database.transaction() as db:
            history = read_target(self._store, project_id, memory_id)
            return compare(db, project_id, memory_id, history) is not None

    def status(self) -> ProjectionStatus:
        try:
            with self._database.transaction(deep=True) as db:
                stale, changes = audit(db, self._store)
                counts = db.execute(
                    """SELECT (SELECT COUNT(*) FROM projects), (SELECT COUNT(*) FROM memories),
                              (SELECT COUNT(*) FROM events), (SELECT COUNT(*) FROM sources),
                              (SELECT COUNT(*) FROM memories WHERE conflicted=1)"""
                ).fetchone()
                return ProjectionStatus(
                    ProjectionState.STALE if stale else ProjectionState.CURRENT,
                    SCHEMA_VERSION, *counts, changes=changes,
                )
        except ProjectionUnavailableError as error:
            return ProjectionStatus(error.state)

    def _populate(self, db: sqlite3.Connection) -> None:
        for project in self._store.list_projects():
            sync_project(db, self._store, project)
        # El bloqueo de SQLite no impide que FileStorage publique eventos en paralelo.
        stale, _ = audit(db, self._store)
        if stale:
            raise ProjectionError("La reconstrucción difiere de los originales. Reintenta la operación.")

    def rebuild(self) -> None:
        with self._database.writer():
            try:
                with self._database.transaction(write=True, deep=True) as db:
                    db.execute("DELETE FROM projects")
                    self._populate(db)
            except ProjectionUnavailableError:
                # El temporal se publica solo después de validar y cerrar todas las tablas.
                with self._database.fresh() as db:
                    self._populate(db)
