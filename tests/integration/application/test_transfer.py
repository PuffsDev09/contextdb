from dataclasses import replace
from pathlib import Path

import pytest

from contextdb.adapters.projection import SQLiteProjection
from contextdb.adapters.storage import DirectoryTransfer, FileStorage
from contextdb.adapters.storage.codec import encode_event
from contextdb.application import Actor, ApprovalRequiredError, ContextDB, Indexing
from contextdb.domain.errors import (
    BranchConflictError, DuplicateEventError, InvalidEventError, UnsupportedSchemaError,
    ValidationError,
)
from contextdb.domain.models import MemoryEvent, Operation, Project
from contextdb.ports.projection import ProjectionState
from contextdb.ports.storage import (
    CorruptDataError, StorageConflictError, StorageError, UnsafePathError,
)

from .conftest import meta


def files(root: Path) -> dict[Path, bytes]:
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}


@pytest.fixture
def target(tmp_path: Path) -> FileStorage:
    return FileStorage(tmp_path / "destino")


@pytest.fixture
def importer(
    tmp_path: Path, actor: Actor, target: FileStorage, exchange: Path
) -> ContextDB:
    projection = SQLiteProjection(tmp_path / "local-2" / "datos.db", target)
    projection.initialize()
    return ContextDB(
        target, actor=actor, projection=projection, transfer=DirectoryTransfer(target, exchange)
    )


def test_t01_portable_round_trip(
    app: ContextDB, store: FileStorage, exchange: Path, importer: ContextDB, target: FileStorage,
    sample_event: MemoryEvent, changes: dict[str, str],
) -> None:
    project = app.get_project("tienda")
    app.create_project(Project("taller", "Taller", "es"))
    app.create_memory("taller", "envio", meta("evt-001"), {**changes, "content": "Solo taller"})
    app.save_source("taller", "nota", "Solo taller")
    app.save_source("tienda", "nota", "# Nota ≥ 150\r\n¡No ejecutar el contenido!\n")
    app.create_memory("tienda", "envio", meta("evt-001"), changes)
    app.update_memory("tienda", "envio", meta("a"), {"content": "Segunda"}, expected_version="evt-001")
    app.archive_memory("tienda", "envio", meta("b"), expected_version="a")
    app.create_memory("tienda", "decision", meta("base"), changes)
    app.update_memory("tienda", "decision", meta("d1"), {"content": "izquierda"}, expected_version="base")
    original = store.root / "projects/tienda"
    branch = replace(
        sample_event, event_id="d2", memory_id="decision", parents=("base",),
        op=Operation.UPDATE, changes={"content": "derecha"},
    )
    (original / "events/decision/d2.json").write_bytes(encode_event(branch))
    # Un JSON válido puede tener espacios y saltos de línea no canónicos.
    manifest = original / "project.json"
    manifest.write_bytes(b"  " + manifest.read_bytes())
    allowed = files(original)
    for name in ("cache.sqlite", "vectors.index", "credentials.json", "file.lock", "note.tmp", ".env"):
        (original / name).write_bytes(b"ficticio")
    (original / ".git").mkdir()
    (original / ".git/config").write_bytes(b"ficticio")
    (original / "sources/archivo.tmp").write_bytes(b"temporal")
    assert app.export_project("tienda") == project
    assert files(exchange) == {Path("projects/tienda") / path: data for path, data in allowed.items()}
    assert importer.import_project("tienda").indexing is Indexing.INDEXED
    assert importer.list_projects() == (project,)
    assert files(target.root / "projects/tienda") == allowed
    for key in ("envio", "decision"):
        assert importer.get_history("tienda", key) == app.get_history("tienda", key)
    assert importer.get_source("tienda", "nota") == app.get_source("tienda", "nota")
    assert importer.get_memory("tienda", "envio") == app.get_memory("tienda", "envio")
    assert importer.active_context("tienda") == ()
    with pytest.raises(BranchConflictError) as error:
        importer.get_memory("tienda", "decision")
    assert error.value.tips == {"d1", "d2"}
    assert importer.projection_status().conflicts == 1
    assert importer.projection_status().state is ProjectionState.CURRENT
    with pytest.raises(StorageConflictError):
        importer.import_project("tienda")
    with pytest.raises(StorageConflictError):
        app.export_project("tienda")
    assert files(target.root / "projects/tienda") == allowed


@pytest.mark.parametrize("damage", [
    "schema", "json", "foreign", "missing", "duplicate", "markdown", "extra", "traversal", "identity",
])
def test_import_validates_everything_before_publication(
    app: ContextDB, exchange: Path, importer: ContextDB, target: FileStorage, damage: str,
    sample_event: MemoryEvent, changes: dict[str, str],
) -> None:
    app.save_source("tienda", "nota", "Prueba")
    app.create_memory("tienda", "m", meta("e1"), changes)
    app.export_project("tienda")
    folder = exchange / "projects/tienda"
    event = folder / "events/m/e1.json"
    if damage == "schema":
        (folder / "project.json").write_bytes(
            (folder / "project.json").read_bytes().replace(b'"schema_version": 1', b'"schema_version": 7')
        )
        error = UnsupportedSchemaError
    elif damage == "json":
        event.write_bytes(b"{")
        error = CorruptDataError
    elif damage == "foreign":
        event.write_bytes(encode_event(replace(sample_event, memory_id="m", project_id="taller", event_id="e1")))
        error = CorruptDataError
    elif damage == "missing":
        event.write_bytes(encode_event(replace(
            sample_event, memory_id="m", event_id="e1", parents=("unknown",), op=Operation.UPDATE,
        )))
        error = InvalidEventError
    elif damage == "duplicate":
        second = folder / "events/otra"
        second.mkdir()
        (second / "e1.json").write_bytes(encode_event(replace(sample_event, memory_id="otra", event_id="e1")))
        error = DuplicateEventError
    elif damage == "markdown":
        (folder / "sources/nota.md").write_bytes(b"\xff")
        error = CorruptDataError
    elif damage == "extra":
        (folder / ".env").write_bytes(b"ficticio")
        error = CorruptDataError
    elif damage == "traversal":
        (folder / "sources/MAL.md").write_bytes(b"test")
        error = ValidationError
    else:
        manifest = folder / "project.json"
        manifest.write_bytes(manifest.read_bytes().replace(b"tienda", b"taller"))
        error = CorruptDataError
    before = files(exchange)
    with pytest.raises(error):
        importer.import_project("tienda")
    assert files(exchange) == before
    assert importer.list_projects() == ()
    assert importer.projection_status().projects == 0
    assert not (target.root / "projects/tienda").exists()
    assert not list(target.root.glob(".contextdb-*"))


def test_import_preserves_published_version_after_index_failure(
    app: ContextDB, importer: ContextDB, db_path: Path, exchange: Path, target: FileStorage,
    tmp_path: Path, changes: dict[str, str],
) -> None:
    app.create_memory("tienda", "m", meta("e1"), changes)
    app.export_project("tienda")
    (tmp_path / "local-2/datos.db").write_bytes(b"indice roto")
    result = importer.import_project("tienda")
    assert result.persisted and result.needs_recovery
    assert importer.get_memory("tienda", "m").version == "e1"
    assert importer.recover_projection().state is ProjectionState.CURRENT


def test_t11_transfer_disallows_linked_files(
    app: ContextDB, importer: ContextDB, target: FileStorage, exchange: Path, tmp_path: Path
) -> None:
    app.save_source("tienda", "nota", "original")
    app.export_project("tienda")
    path = exchange / "projects/tienda/sources/nota.md"
    (tmp_path / "alias.md").hardlink_to(path)
    with pytest.raises(UnsafePathError):
        importer.import_project("tienda")
    assert target.list_projects() == ()


def test_exchange_roots_and_authority(
    store: FileStorage, exchange: Path, target: FileStorage, app: ContextDB
) -> None:
    with pytest.raises(UnsafePathError):
        DirectoryTransfer(store, store.root / "projects")
    app.export_project("tienda")
    service = ContextDB(
        target, actor=Actor("usuario", True, True), transfer=DirectoryTransfer(target, exchange)
    )
    with pytest.raises(ApprovalRequiredError):
        service.import_project("tienda")
    assert not target.list_projects()


def test_rename_failure_leaves_other_projects_intact_and_allows_retry(
    app: ContextDB, importer: ContextDB, target: FileStorage, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = Project("taller", "Taller de prueba", "es")
    importer.create_project(other)
    app.save_source("tienda", "nota", "Solo tienda")
    app.export_project("tienda")
    before = files(target.root / "projects")

    def fail_publication(stage: Path, destination: Path) -> None:
        assert (stage / "sources/nota.md").is_file()
        assert not destination.exists()
        assert importer.list_projects() == (other,)
        raise PermissionError("Destino de prueba ocupado")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", fail_publication)
        with pytest.raises(StorageError):
            importer.import_project("tienda")
    assert files(target.root / "projects") == before
    assert importer.projection_status().projects == 1
    assert not list(target.root.glob(".contextdb-*"))
    assert importer.import_project("tienda").indexing is Indexing.INDEXED
    assert importer.get_source("tienda", "nota") == "Solo tienda"
