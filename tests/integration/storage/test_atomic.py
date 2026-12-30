import multiprocessing
from dataclasses import replace
from multiprocessing.queues import Queue
from multiprocessing.synchronize import Barrier
from pathlib import Path

import pytest

from contextdb.adapters.storage import FileStorage, local
from contextdb.adapters.storage.codec import decode_event, encode_event
from contextdb.domain.errors import VersionConflictError
from contextdb.domain.models import MemoryEvent, Project
from contextdb.ports.storage import (
    ProjectLockError,
    StorageConflictError,
    StorageError,
    StoragePermissionError,
)


def _compete(root: Path, payload: bytes, barrier: Barrier, results: Queue) -> None:
    store = FileStorage(root)
    event = decode_event(payload)
    barrier.wait(timeout=20)
    try:
        state = store.append_event(event, expected_version="evt-001")
    except VersionConflictError as conflict:
        results.put(("conflict", conflict.current))
    else:
        results.put(("saved", state.version))


def test_two_processes_one_version(
    tmp_path: Path, store: FileStorage, sample_event: MemoryEvent, change: MemoryEvent
) -> None:
    store.append_event(sample_event)
    rival = replace(change, event_id="b", changes={"content": "Otra decisión"})
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    results = context.Queue()
    children = [
        context.Process(target=_compete, args=(tmp_path, encode_event(event), barrier, results))
        for event in (change, rival)
    ]
    for child in children:
        child.start()
    try:
        for child in children:
            child.join(timeout=30)
            assert child.exitcode == 0
        winner = store.get_memory("tienda", "envio-gratis").version
        assert winner in {"a", "b"}
        assert sorted(results.get(timeout=5) for _ in children) == [
            ("conflict", winner), ("saved", winner)
        ]
        assert len(store.read_history("tienda", "envio-gratis")) == 2
    finally:
        for child in children:
            if child.is_alive():
                child.terminate()
                child.join(timeout=5)
        results.close()


def test_lock_is_per_project(store: FileStorage, tmp_path: Path, sample_event: MemoryEvent) -> None:
    other = FileStorage(tmp_path, lock_timeout=0.05)
    with local.project_lock(tmp_path, "tienda", 1):
        with pytest.raises(ProjectLockError):
            other.append_event(sample_event)
        other.create_project(Project("taller", "Taller", "es"))
        other.save_source("taller", "guia", "Prueba")
    assert store.list_memory_ids("tienda") == ()
    store.append_event(sample_event)
    assert other.get_event(sample_event.reference) == sample_event


def test_interrupted_flush(
    store: FileStorage, tmp_path: Path, sample_event: MemoryEvent, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(fd: int) -> None:
        raise OSError("Interrupción antes de confirmar datos")

    with monkeypatch.context() as patch:
        patch.setattr(local.os, "fsync", interrupt)
        with pytest.raises(StorageError, match="Interrupción"):
            store.append_event(sample_event)
    assert store.list_memory_ids("tienda") == ()
    assert not list(tmp_path.rglob("*.tmp"))
    assert not list(tmp_path.rglob("evt-001.json"))
    assert store.append_event(sample_event).version == sample_event.event_id


def test_interrupted_publication(
    store: FileStorage, tmp_path: Path, sample_event: MemoryEvent, change: MemoryEvent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store.append_event(sample_event)

    def interrupt(temporary: Path, destination: Path) -> None:
        assert temporary.parent == destination.parent
        assert temporary.read_bytes() == encode_event(change)
        assert not destination.exists()
        raise PermissionError("Acceso de prueba denegado")

    with monkeypatch.context() as patch:
        patch.setattr(local, "_publish", interrupt)
        with pytest.raises(StoragePermissionError):
            store.append_event(change, expected_version="evt-001")
    assert not list(tmp_path.rglob("*.tmp"))
    assert store.read_history("tienda", "envio-gratis") == (sample_event,)
    store.append_event(change, expected_version="evt-001")


def test_exclusive_publication(
    store: FileStorage, tmp_path: Path, sample_event: MemoryEvent, monkeypatch: pytest.MonkeyPatch
) -> None:
    publish = local._publish
    path = tmp_path / "projects/tienda/events/envio-gratis/evt-001.json"

    def race(temporary: Path, destination: Path) -> None:
        destination.write_bytes(b"original")
        publish(temporary, destination)

    monkeypatch.setattr(local, "_publish", race)
    with pytest.raises(StorageConflictError):
        store.append_event(sample_event)
    assert path.read_bytes() == b"original"
    assert not list(tmp_path.rglob("*.tmp"))


def test_abandoned_temporary_file(store: FileStorage, tmp_path: Path, sample_event: MemoryEvent) -> None:
    store.append_event(sample_event)
    leftover = tmp_path / "projects/tienda/events/envio-gratis/.contextdb-abcd.tmp"
    leftover.write_bytes(b"{")
    assert store.read_history("tienda", "envio-gratis") == (sample_event,)
    assert leftover.read_bytes() == b"{"
