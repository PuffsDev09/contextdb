import os
import subprocess
from pathlib import Path

import pytest

from contextdb.adapters.storage import FileStorage
from contextdb.domain.errors import ValidationError
from contextdb.domain.models import MemoryEvent, Project
from contextdb.ports.storage import CorruptDataError, UnsafePathError


def _link_directory(link: Path, target: Path) -> None:
    if os.name == "nt":
        # Las uniones de directorio funcionan sin el permiso de crear enlaces simbólicos.
        subprocess.run(
            ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
            check=True, capture_output=True, timeout=10,
        )
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("key", ["..", "../otro", r"..\otro", "/ruta", r"C:\datos", "nul", "lpt1", "a:b"])
def test_reject_paths(store: FileStorage, key: str) -> None:
    with pytest.raises(ValidationError):
        store.get_project(key)
    with pytest.raises(ValidationError):
        store.read_history("tienda", key)
    with pytest.raises(ValidationError):
        store.save_source("tienda", key, "texto")
    with pytest.raises(ValidationError):
        store.get_source(key, "nota")
    assert store.list_source_ids("tienda") == ()


@pytest.mark.parametrize("part", ["projects", ".locks", "root", "ancestor"])
def test_linked_root_or_control_directory(tmp_path: Path, part: str) -> None:
    outside = tmp_path / "externo"
    outside.mkdir()
    root = tmp_path / "almacen"
    if part in ("root", "ancestor"):
        _link_directory(root, outside)
        if part == "ancestor":
            root = root / "subdirectorio"
    else:
        root.mkdir()
        _link_directory(root / part, outside)
    with pytest.raises(UnsafePathError):
        FileStorage(root).create_project(Project("tienda", "Prueba", "es"))
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("part", ["events", "events/envio-gratis", "sources"])
def test_redirected_project_data(tmp_path: Path, part: str, sample_event: MemoryEvent) -> None:
    outside = tmp_path / "externo"
    outside.mkdir()
    store = FileStorage(tmp_path / "datos")
    store.create_project(Project("tienda", "Tienda", "es"))
    link = tmp_path / "datos/projects/tienda" / part
    link.parent.mkdir(parents=True, exist_ok=True)
    _link_directory(link, outside)
    if part == "sources":
        with pytest.raises(UnsafePathError):
            store.save_source("tienda", "nota", "texto")
        with pytest.raises(UnsafePathError):
            store.get_source("tienda", "nota")
    else:
        with pytest.raises(UnsafePathError):
            store.append_event(sample_event)
        with pytest.raises(UnsafePathError):
            store.list_memory_ids("tienda")
    assert list(outside.iterdir()) == []


def test_reject_hard_link(tmp_path: Path, store: FileStorage) -> None:
    other = tmp_path / "otro.md"
    other.write_bytes(b"original")
    destination = tmp_path / "projects/tienda/sources/nota.md"
    destination.parent.mkdir()
    destination.hardlink_to(other)
    with pytest.raises(UnsafePathError):
        store.get_source("tienda", "nota")
    with pytest.raises(UnsafePathError):
        store.save_source("tienda", "nota", "cambio")
    assert other.read_bytes() == b"original"


def test_misplaced_manifest(store: FileStorage, tmp_path: Path) -> None:
    manifest = tmp_path / "projects/tienda/project.json"
    original = manifest.read_bytes().replace(b'"tienda"', b'"taller"')
    manifest.write_bytes(original)
    with pytest.raises(CorruptDataError):
        store.get_project("tienda")
    with pytest.raises(CorruptDataError):
        store.save_source("tienda", "nota", "texto")
    assert manifest.read_bytes() == original


def test_corrupt_source(store: FileStorage, tmp_path: Path) -> None:
    store.save_source("tienda", "guia", "Prueba")
    path = tmp_path / "projects/tienda/sources/guia.md"
    path.write_bytes(b"\xff")
    with pytest.raises(CorruptDataError):
        store.save_source("tienda", "guia", "Otra prueba")
    assert path.read_bytes() == b"\xff"
