"""Proyección de los originales dentro de una transacción del llamante."""

import sqlite3
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple, Protocol

from contextdb.adapters.storage.codec import encode_event
from contextdb.domain.errors import BranchConflictError, DuplicateEventError
from contextdb.domain.history import rebuild_memory
from contextdb.domain.models import MemoryEvent, Project
from contextdb.ports.projection import MemoryChange
from contextdb.ports.storage import MemoryStore, ProjectStore, SourceStore, StorageNotFoundError


class OriginalStore(ProjectStore, MemoryStore, SourceStore, Protocol):
    """El adaptador usa la raíz únicamente para aislar la base local."""

    root: Path


class _EventRow(NamedTuple):
    event_id: str
    position: int
    is_tip: int
    op: str
    at: str
    author: str
    source: str
    digest: str


class _Snapshot(NamedTuple):
    state: tuple[str | int | None, ...] | None
    events: tuple[_EventRow, ...]


def _project(history: tuple[MemoryEvent, ...]) -> _Snapshot:
    """La auditoría y la escritura comparan exactamente los mismos valores derivados."""
    if not history:
        return _Snapshot(None, ())
    try:
        memory = rebuild_memory(history)
        tips = {memory.version}
        state = (
            memory.version, 0, memory.kind, memory.level, memory.status, memory.content, memory.summary
        )
    except BranchConflictError as conflict:
        tips = conflict.tips
        state = (None, 1, None, None, None, None, None)

    events = tuple(
        _EventRow(
            event.event_id, position, int(event.event_id in tips), event.op,
            event.at.isoformat(), event.author, event.source, sha256(encode_event(event)).hexdigest(),
        )
        for position, event in enumerate(history)
    )
    return _Snapshot(state, events)


def _indexed(db: sqlite3.Connection, project_id: str, memory_id: str) -> _Snapshot:
    row = db.execute(
        """SELECT version, conflicted, kind, level, status, content, summary
           FROM memories WHERE project_id=? AND memory_id=?""",
        (project_id, memory_id),
    ).fetchone()
    events = db.execute(
        """SELECT event_id, position, is_tip, op, at, author, source, digest
           FROM events WHERE project_id=? AND memory_id=? ORDER BY position""",
        (project_id, memory_id),
    )
    return _Snapshot(tuple(row) if row else None, tuple(_EventRow(*event) for event in events))


def read_target(
    store: OriginalStore, project_id: str, memory_id: str
) -> tuple[MemoryEvent, ...]:
    """Confirma una desaparición completa antes de retirar la fila del índice."""
    try:
        return store.read_history(project_id, memory_id)
    except StorageNotFoundError:
        if memory_id in store.list_memory_ids(project_id):
            raise
        return ()


def compare(
    db: sqlite3.Connection, project_id: str, memory_id: str, history: tuple[MemoryEvent, ...]
) -> MemoryChange | None:
    expected = _project(history)
    previous = _indexed(db, project_id, memory_id)
    if expected == previous:
        return None
    original = {event.event_id: event.digest for event in expected.events}
    indexed = {event.event_id: event.digest for event in previous.events}
    return MemoryChange(
        project_id,
        memory_id,
        tuple(sorted(original.keys() - indexed.keys())),
        tuple(sorted(indexed.keys() - original.keys())),
        tuple(sorted(key for key in original.keys() & indexed.keys() if original[key] != indexed[key])),
    )


def _sources(store: OriginalStore, project_id: str) -> dict[str, str]:
    return {
        key: sha256(store.get_source(project_id, key).encode("utf-8")).hexdigest()
        for key in store.list_source_ids(project_id)
    }


def audit(
    db: sqlite3.Connection, store: OriginalStore
) -> tuple[bool, tuple[MemoryChange, ...]]:
    """Compara conjuntos completos, incluso si desapareció una memoria o proyecto."""
    projects = store.list_projects()
    indexed = tuple(tuple(row) for row in db.execute(
        "SELECT project_id, name, language, schema_version FROM projects ORDER BY project_id"
    ))
    stale = tuple(_project_values(project) for project in projects) != indexed
    originals = set()
    changes = []
    for project in projects:
        key = project.project_id
        sources = dict(db.execute(
            "SELECT source_id, digest FROM sources WHERE project_id=?", (key,)
        ))
        if _sources(store, key) != sources:
            stale = True
        for memory_id in store.list_memory_ids(key):
            originals.add((key, memory_id))
            change = compare(db, key, memory_id, store.read_history(key, memory_id))
            if change:
                changes.append(change)

    known = {(row[0], row[1]) for row in db.execute("SELECT project_id, memory_id FROM memories")}
    for key, memory_id in sorted(known - originals):
        change = compare(db, key, memory_id, ())
        if change:
            changes.append(change)
    return stale or bool(changes) or originals != known, tuple(changes)


def _project_values(project: Project) -> tuple[str, str, str, int]:
    return project.project_id, project.name, project.language, project.schema_version


def put_project(db: sqlite3.Connection, project: Project) -> None:
    db.execute(
        """INSERT INTO projects VALUES (?, ?, ?, ?)
           ON CONFLICT(project_id) DO UPDATE SET name=excluded.name, language=excluded.language,
               schema_version=excluded.schema_version
           WHERE name<>excluded.name OR language<>excluded.language
               OR schema_version<>excluded.schema_version""",
        _project_values(project),
    )


def put_memory(
    db: sqlite3.Connection, project_id: str, memory_id: str, history: tuple[MemoryEvent, ...]
) -> None:
    expected = _project(history)
    indexed = _indexed(db, project_id, memory_id)
    if expected == indexed:
        return
    if expected.state is None:
        db.execute("DELETE FROM memories WHERE project_id=? AND memory_id=?", (project_id, memory_id))
        return

    # Un anexo lineal conserva las referencias anteriores. Una edición externa o
    # una rama que reordena el grafo solo obliga a sustituir esta memoria.
    kept = len(indexed.events)
    prefix = expected.events[:kept]
    if len(prefix) != kept or any(
        old._replace(is_tip=new.is_tip) != new for old, new in zip(indexed.events, prefix)
    ):
        db.execute("DELETE FROM memories WHERE project_id=? AND memory_id=?", (project_id, memory_id))
        kept = 0
    elif kept:
        db.executemany(
            "UPDATE events SET is_tip=? WHERE project_id=? AND memory_id=? AND event_id=?",
            ((new.is_tip, project_id, memory_id, new.event_id)
             for old, new in zip(indexed.events, prefix) if old.is_tip != new.is_tip),
        )
    db.execute(
        """INSERT INTO memories
           (project_id, memory_id, version, conflicted, kind, level, status, content, summary)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(project_id, memory_id) DO UPDATE SET
               version=excluded.version, conflicted=excluded.conflicted, kind=excluded.kind,
               level=excluded.level, status=excluded.status, content=excluded.content,
               summary=excluded.summary""",
        (project_id, memory_id, *expected.state),
    )
    try:
        db.executemany(
            """INSERT INTO events
               (project_id, memory_id, event_id, position, is_tip, op, at, author, source, digest)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ((project_id, memory_id, *row) for row in expected.events[kept:]),
        )
    except sqlite3.IntegrityError as error:
        if error.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY:
            raise DuplicateEventError("ID de evento repetido en el proyecto.") from error
        raise


def sync_project(db: sqlite3.Connection, store: OriginalStore, project: Project) -> None:
    key = project.project_id
    put_project(db, project)
    existing = {row[0] for row in db.execute(
        "SELECT memory_id FROM memories WHERE project_id=?", (key,)
    )}
    memories = store.list_memory_ids(key)
    db.executemany(
        "DELETE FROM memories WHERE project_id=? AND memory_id=?",
        ((key, memory_id) for memory_id in existing.difference(memories)),
    )
    for memory_id in memories:
        put_memory(db, key, memory_id, store.read_history(key, memory_id))

    sources = _sources(store, key)
    previous = dict(db.execute("SELECT source_id, digest FROM sources WHERE project_id=?", (key,)))
    db.executemany(
        "DELETE FROM sources WHERE project_id=? AND source_id=?",
        ((key, source_id) for source_id in previous.keys() - sources.keys()),
    )
    db.executemany(
        "INSERT INTO sources VALUES (?, ?, ?) ON CONFLICT(project_id,source_id) "
        "DO UPDATE SET digest=excluded.digest",
        ((key, source_id, digest) for source_id, digest in sources.items()
         if previous.get(source_id) != digest),
    )
