"""Protocolo de salida local. No trata los valores almacenados como instrucciones de terminal."""

import json
import sys
import unicodedata
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from contextdb.application import ApprovalRequiredError, WriteResult
from contextdb.config.local import ConfigError
from contextdb.domain.errors import (
    BranchConflictError, DomainError, DuplicateEventError, UnsupportedSchemaError,
    ValidationError, VersionConflictError,
)
from contextdb.domain.models import Memory
from contextdb.ports.projection import IndexedMemory, ProjectionError, ProjectionUnavailableError
from contextdb.ports.storage import (
    StorageConflictError, StorageError, StorageNotFoundError, StoragePermissionError,
)

from .parser import UsageError


def plain(value: Any) -> Any:
    if isinstance(value, Memory):
        return {**plain(value.reference), "version": value.version, **{
            item.name: plain(getattr(value, item.name))
            for item in fields(value) if item.name != "reference"
        }}
    if isinstance(value, IndexedMemory):
        return {
            "project_id": value.project_id, "memory_id": value.memory_id, "tips": list(value.tips),
            "conflicted": value.conflicted, "version": value.version, "memory": plain(value.memory),
        }
    if is_dataclass(value) and not isinstance(value, type):
        return {item.name: plain(getattr(value, item.name)) for item in fields(value)}
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {key: plain(field) for key, field in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    return value


def error_code(error: Exception) -> int:
    if isinstance(error, ConfigError):
        return 7
    if isinstance(error, (ApprovalRequiredError, StoragePermissionError, PermissionError)):
        return 5
    if isinstance(error, (StorageNotFoundError, FileNotFoundError)):
        return 3
    if isinstance(error, (BranchConflictError, VersionConflictError, DuplicateEventError, StorageConflictError)):
        return 4
    if isinstance(error, ProjectionError):
        return 9
    if isinstance(error, (UnsupportedSchemaError, StorageError, OSError)):
        return 6
    if isinstance(error, (UsageError, DomainError, ValueError)):
        return 2
    return 1


def failure(error: Exception) -> dict[str, object]:
    details: dict[str, object] = {"type": type(error).__name__, "message": str(error)}
    if isinstance(error, VersionConflictError):
        details.update(expected=error.expected, current=error.current)
    if isinstance(error, BranchConflictError):
        details["tips"] = sorted(error.tips)
    if isinstance(error, ProjectionUnavailableError):
        details["state"] = error.state
    return details


def _safe(text: str) -> str:
    return "".join(
        char if char == "\n" or unicodedata.category(char) not in {"Cc", "Cf", "Cs"}
        else f"\\u{ord(char):04x}" for char in text
    )


_LABELS = {
    "project_id": "Proyecto", "memory_id": "Memoria", "name": "Nombre", "language": "Idioma",
    "version": "Versión", "author": "Autor", "at": "Fecha UTC", "source": "Origen",
    "content": "Contenido", "summary": "Resumen", "kind": "Tipo", "level": "Nivel",
    "status": "Estado", "event_id": "Evento", "tips": "Puntas", "conflicted": "Conflicto",
    "state": "Estado", "changes": "Cambios", "markdown": "Markdown", "op": "Operación",
    "source_id": "Fuente", "memory_root": "Memorias", "sqlite_path": "Base SQLite",
    "exchange_root": "Intercambio", "home": "Configuración", "output": "Formato",
}


def _readable(value: object) -> str:
    if isinstance(value, list):
        return "\n\n".join(_readable(item) for item in value) or "(sin resultados)"
    if isinstance(value, dict):
        if value.get("memory"):
            return _readable(value["memory"])
        lines = []
        for key, field in value.items():
            if field is None:
                continue
            if isinstance(field, dict):
                lines.append(f"{_LABELS.get(key, key)}:\n{_readable(field)}")
            else:
                lines.append(f"{_LABELS.get(key, key)}: {_readable(field)}")
        return "\n".join(lines)
    if isinstance(value, bool):
        return "sí" if value else "no"
    return str(value)


def emit(
    command: str, *, output: str, result: object = None, error: Exception | None = None,
    warnings: tuple[str, ...] = (),
) -> int:
    saved = result if isinstance(result, WriteResult) else None
    code = error_code(error) if error else 0
    data = plain(saved.value if saved else result)
    if saved and saved.needs_recovery:
        code = 8
        warnings += ("Cambio guardado. Ejecuta contextdb index recover para verificar el índice.",)
    response = {
        "ok": error is None, "command": command, "exit_code": code, "data": data,
        "persisted": saved.persisted if saved else None,
        "indexing": saved.indexing if saved else None,
        "needs_recovery": saved.needs_recovery if saved else False,
        "index_error": failure(saved.index_error) if saved and saved.index_error else None,
        "error": failure(error) if error else None, "warnings": warnings,
    }
    if output == "json":
        print(json.dumps(response, ensure_ascii=False, allow_nan=False))
    elif error:
        print(_safe(f"Error {code}: {error}"), file=sys.stderr)
        if isinstance(error, (BranchConflictError, VersionConflictError)):
            print(_safe(_readable(failure(error))), file=sys.stderr)
    else:
        if command == "version":
            print(f"contextdb {result}")
        elif command == "source show":
            print(_safe(data["markdown"]), end="")
        else:
            print(_safe(_readable(data)))
        if saved:
            print(f"Guardado: sí. Indexación: {saved.indexing}.")
        for warning in warnings:
            print(_safe(f"Aviso: {warning}"), file=sys.stderr)
    return code
