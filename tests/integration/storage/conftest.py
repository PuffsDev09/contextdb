from dataclasses import replace
from pathlib import Path

import pytest

from contextdb.adapters.storage import FileStorage
from contextdb.domain.models import MemoryEvent, Operation, Project


@pytest.fixture
def store(tmp_path: Path) -> FileStorage:
    storage = FileStorage(tmp_path)
    storage.create_project(Project("tienda", "Tienda de prueba", "es"))
    return storage


@pytest.fixture
def change(sample_event: MemoryEvent) -> MemoryEvent:
    return replace(
        sample_event,
        event_id="a",
        parents=(sample_event.event_id,),
        op=Operation.UPDATE,
        changes={"content": "Envío gratuito desde S/ 180 inclusive."},
    )
