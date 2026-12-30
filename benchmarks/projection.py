"""Ejecutar con el Python editable del proyecto desde la raíz: python benchmarks/projection.py."""

import sqlite3
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from contextdb.adapters.projection import SQLiteProjection
from contextdb.adapters.storage import FileStorage
from contextdb.adapters.storage.codec import encode_event
from contextdb.domain.models import Memory, MemoryEvent, Operation, Project
from contextdb.ports.projection import MemoryQuery


def prepare(store: FileStorage, size: int) -> MemoryEvent:
    store.create_project(Project("tienda", "Tienda ficticia", "es"))
    for number in range(size):
        event = MemoryEvent(
            project_id="tienda", memory_id=f"mem-{number:04}", event_id=f"evt-{number:04}",
            schema_version=1, parents=(), op=Operation.CREATE, author="prueba",
            source="manual", at=datetime(2026, 1, 1, tzinfo=UTC),
            changes={
                "kind": "decision", "level": f"L{number % 4}", "status": "active",
                "content": f"Envío gratuito en la zona {number} desde S/ {150 + number}.",
                "summary": f"Zona {number} ≥ S/ {150 + number}.",
            },
        )
        # Sembrar directamente los JSON evita medir la detección de duplicados del escritor.
        folder = store.root / "projects/tienda/events" / event.memory_id
        folder.mkdir(parents=True)
        (folder / f"{event.event_id}.json").write_bytes(encode_event(event))
    return event


def direct(store: FileStorage) -> tuple[Memory, ...]:
    return tuple(store.get_memory("tienda", key) for key in store.list_memory_ids("tienda"))


def indexed(index: SQLiteProjection, size: int) -> tuple[Memory | None, ...]:
    return tuple(row.memory for row in index.list_memories("tienda", MemoryQuery(limit=size)))


def measure(root: Path, size: int) -> None:
    store = FileStorage(root / "originals")
    start = perf_counter()
    event = prepare(store, size)
    preparation = perf_counter() - start
    builds = []
    for attempt in range(3):
        path = root / f"index-{attempt}.sqlite"
        index = SQLiteProjection(path, store)
        start = perf_counter()
        index.rebuild()
        builds.append(perf_counter() - start)
    original = direct(store)
    assert len(original) == size and indexed(index, size) == original
    file_times = []
    sql_times = []
    for attempt in range(5):
        order = ("files", "sql") if attempt % 2 == 0 else ("sql", "files")
        for method in order:
            start = perf_counter()
            result = direct(store) if method == "files" else indexed(index, size)
            elapsed = perf_counter() - start
            assert result == original
            (file_times if method == "files" else sql_times).append(elapsed)
    size_bytes = path.stat().st_size
    updates = []
    for step in range(5):
        event = replace(
            event, parents=(event.event_id,), event_id=f"update-{step}", op=Operation.UPDATE,
            changes={"content": f"Cambio ficticio {step}."},
        )
        store.append_event(event, expected_version=event.parents[0])
        start = perf_counter()
        index.update_memory("tienda", event.memory_id)
        updates.append(perf_counter() - start)
        assert index.get_memory("tienda", event.memory_id).memory == store.get_memory(
            "tienda", event.memory_id
        )
    assert direct(store) == indexed(index, size)
    print(
        f"{size} prep_s={preparation:.3f} files_ms={median(file_times)*1000:.3f} "
        f"sql_ms={median(sql_times)*1000:.3f} build_ms={median(builds)*1000:.3f} "
        f"update_ms={median(updates)*1000:.3f} bytes={size_bytes} equal=True", flush=True,
    )


if __name__ == "__main__":
    print(sys.platform, sys.version, sqlite3.sqlite_version, flush=True)
    for count in (100, 500, 1000):
        with TemporaryDirectory() as directory:
            measure(Path(directory), count)
