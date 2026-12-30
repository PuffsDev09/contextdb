from datetime import UTC, datetime
from pathlib import Path

import pytest

from contextdb.adapters.projection import SQLiteProjection
from contextdb.adapters.storage import DirectoryTransfer, FileStorage
from contextdb.application import Actor, ContextDB, EventMetadata
from contextdb.domain.models import Project


@pytest.fixture
def store(tmp_path: Path) -> FileStorage:
    return FileStorage(tmp_path / "originales")


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "datos-locales" / "prueba.sqlite"


@pytest.fixture
def index(store: FileStorage, db_path: Path) -> SQLiteProjection:
    projection = SQLiteProjection(db_path, store, timeout=0.05)
    projection.initialize()
    return projection


@pytest.fixture
def actor() -> Actor:
    return Actor("usuario", is_ai=False, can_confirm=True)


@pytest.fixture
def exchange(tmp_path: Path) -> Path:
    return tmp_path / "intercambio"


@pytest.fixture
def app(
    actor: Actor, store: FileStorage, index: SQLiteProjection, exchange: Path
) -> ContextDB:
    service = ContextDB(
        store, actor=actor, projection=index, transfer=DirectoryTransfer(store, exchange)
    )
    service.create_project(Project("tienda", "Tienda ficticia", "es"))
    return service


def meta(key: str) -> EventMetadata:
    return EventMetadata(key, datetime(2026, 12, 29, 15, tzinfo=UTC), "manual-" + key)


@pytest.fixture
def changes() -> dict[str, str]:
    return {
        "kind": "decision", "status": "active", "level": "L2",
        "content": "Envío gratis desde S/ 150.", "summary": "Envío ≥ S/ 150.",
    }
