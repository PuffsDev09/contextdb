from dataclasses import replace
from pathlib import Path

import pytest

from contextdb.adapters.projection import SQLiteProjection
from contextdb.adapters.storage import FileStorage
from contextdb.domain.models import MemoryEvent, Operation, Project


@pytest.fixture
def store(tmp_path: Path, sample_event: MemoryEvent) -> FileStorage:
    storage = FileStorage(tmp_path / "originales")
    storage.create_project(Project("tienda", "Tienda de prueba", "es"))
    storage.append_event(sample_event)
    return storage


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "local" / "memorias.sqlite3"


@pytest.fixture
def index(store: FileStorage, path: Path) -> SQLiteProjection:
    projection = SQLiteProjection(path, store)
    projection.rebuild()
    return projection


@pytest.fixture
def change(sample_event: MemoryEvent) -> MemoryEvent:
    return replace(
        sample_event, event_id="a", parents=(sample_event.event_id,), op=Operation.UPDATE,
        changes={"content": "Envío gratuito desde S/ 180 inclusive."},
    )
