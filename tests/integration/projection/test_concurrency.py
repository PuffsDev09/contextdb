from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event

import pytest

from contextdb.adapters.projection import SQLiteProjection
from contextdb.adapters.storage import FileStorage
from contextdb.domain.models import MemoryEvent
from contextdb.ports.projection import ProjectionBusyError, ProjectionError, ProjectionState


def test_reader_sees_previous_complete_generation(
    store: FileStorage, index: SQLiteProjection, path: Path, change: MemoryEvent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    previous = index.list_memories("tienda")
    expected = store.append_event(change, expected_version="evt-001")
    entered = Event()
    resume = Event()
    original = store.list_projects

    def pause_after_delete():
        entered.set()
        assert resume.wait(timeout=10)
        return original()

    monkeypatch.setattr(store, "list_projects", pause_after_delete)
    other = SQLiteProjection(path, store, timeout=0.05)
    with ThreadPoolExecutor(max_workers=1) as workers:
        rebuilding = workers.submit(index.rebuild)
        try:
            assert entered.wait(timeout=10)
            assert other.list_memories("tienda") == previous
            with pytest.raises(ProjectionBusyError):
                other.rebuild()
            with pytest.raises(ProjectionBusyError):
                other.update_memory("tienda", change.memory_id)
        finally:
            resume.set()
        rebuilding.result(timeout=10)
    assert other.get_memory("tienda", change.memory_id).memory == expected


def test_concurrent_builders_on_missing_index(
    store: FileStorage, path: Path, change: MemoryEvent
) -> None:
    current = store.append_event(change, expected_version="evt-001")
    barrier = Barrier(2)

    def build() -> None:
        index = SQLiteProjection(path, store)
        barrier.wait(timeout=10)
        index.rebuild()

    with ThreadPoolExecutor(max_workers=2) as workers:
        pending = [workers.submit(build) for _ in range(2)]
        for job in pending:
            job.result(timeout=15)

    projection = SQLiteProjection(path, store)
    report = projection.status()
    assert report.state is ProjectionState.CURRENT
    assert (report.projects, report.memories, report.events) == (1, 1, 2)
    assert projection.get_memory("tienda", change.memory_id).memory == current


@pytest.mark.parametrize("existing", [False, True])
def test_rebuild_does_not_publish_if_originals_change_during_build(
    store: FileStorage, path: Path, change: MemoryEvent, existing: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    index = SQLiteProjection(path, store)
    if existing:
        index.rebuild()
    read = store.read_history

    def change_after_read(project_id: str, memory_id: str) -> tuple[MemoryEvent, ...]:
        history = read(project_id, memory_id)
        store.append_event(change, expected_version="evt-001")
        return history

    with monkeypatch.context() as patch:
        patch.setattr(store, "read_history", change_after_read)
        with pytest.raises(ProjectionError, match="originales"):
            index.rebuild()
    assert path.exists() == existing
    if existing:
        assert index.indexed_version("tienda", change.memory_id) == "evt-001"
    index.rebuild()
    assert index.get_memory("tienda", change.memory_id).memory == store.get_memory(
        "tienda", change.memory_id
    )
