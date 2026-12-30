"""Formatos v1 en UTF-8. El dominio valida los valores reconstruidos."""

import json
import re
from dataclasses import asdict, fields
from datetime import UTC, datetime
from typing import Any

from contextdb.domain.errors import UnsupportedSchemaError, ValidationError
from contextdb.domain.models import MemoryEvent, Project
from contextdb.ports.storage import CorruptDataError


def _encode(data: dict[str, Any]) -> bytes:
    text = json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2)
    return (text + "\n").encode("utf-8")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise CorruptDataError("El JSON contiene claves repetidas.")
    return result


def _invalid_constant(value: str) -> None:
    raise CorruptDataError(f"Constante JSON inválida: {value}.")


def _decode[T: (Project, MemoryEvent)](raw: bytes, model: type[T]) -> T:
    try:
        data = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_invalid_constant
        )
        if not isinstance(data, dict) or set(data) != {field.name for field in fields(model)}:
            raise CorruptDataError(f"Campos incompatibles para {model.__name__}.")
        # Las secuencias JSON escapadas también deben representar texto UTF-8 válido.
        json.dumps(data, ensure_ascii=False).encode("utf-8")
        if model is MemoryEvent:
            stamp = data["at"]
            if not isinstance(stamp, str) or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)",
                stamp,
            ):
                raise CorruptDataError("at requiere fecha y hora ISO 8601 en UTC.")
            data["at"] = datetime.fromisoformat(stamp)
        return model(**data)
    except UnsupportedSchemaError:
        raise
    except (ValueError, TypeError, RecursionError, ValidationError) as error:
        raise CorruptDataError(f"Datos inválidos para {model.__name__}.") from error


def encode_project(project: Project) -> bytes:
    return _encode(asdict(project))


def decode_project(raw: bytes) -> Project:
    return _decode(raw, Project)


def encode_event(event: MemoryEvent) -> bytes:
    data = {field.name: getattr(event, field.name) for field in fields(event)}
    data["at"] = event.at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    data["changes"] = dict(event.changes)
    return _encode(data)


def decode_event(raw: bytes) -> MemoryEvent:
    return _decode(raw, MemoryEvent)
