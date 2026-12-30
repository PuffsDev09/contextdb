import json
from dataclasses import replace
from datetime import UTC

import pytest

from contextdb.adapters.storage.codec import (
    decode_event,
    decode_project,
    encode_event,
    encode_project,
)
from contextdb.domain.errors import UnsupportedSchemaError
from contextdb.domain.models import MemoryEvent, Operation, Project
from contextdb.ports.storage import CorruptDataError


def test_project_round_trip() -> None:
    project = Project("tienda", "Tienda del Perú 🛒", "es")
    raw = encode_project(project)
    assert "Perú 🛒" in raw.decode("utf-8")
    assert decode_project(raw) == project
    assert encode_project(decode_project(raw)) == raw


def test_event_round_trip(sample_event: MemoryEvent) -> None:
    event = replace(
        sample_event,
        at=sample_event.at.replace(microsecond=123456),
        author="María",
        changes={**sample_event.changes, "content": '¡Hola! "ñ"\n第二行', "summary": None},
    )
    raw = encode_event(event)
    assert json.loads(raw)["at"] == "2026-12-29T15:00:00.123456Z"
    assert "第二行" in raw.decode("utf-8")
    reversed_changes = dict(reversed(list(event.changes.items())))
    assert encode_event(replace(event, changes=reversed_changes)) == raw
    recovered = decode_event(raw)
    assert recovered == event
    assert recovered.at.tzinfo == UTC
    assert recovered.op is Operation.CREATE
    assert recovered.parents == ()
    assert recovered.changes["summary"] is None
    assert type(recovered.schema_version) is int


def test_partial_changes_and_utc_offset(sample_event: MemoryEvent) -> None:
    event = replace(
        sample_event, event_id="b", parents=("evt-001",), op=Operation.UPDATE, changes={"level": "L0"}
    )
    raw = encode_event(event)
    assert decode_event(raw.replace(b"00Z", b"00+00:00")) == event
    assert json.loads(raw)["changes"] == {"level": "L0"}
    assert json.loads(raw)["parents"] == ["evt-001"]


@pytest.mark.parametrize(
    "raw",
    [b"{", b"\xff", b"[]", b"null", b'{"a":1,"a":2}', b'{"a":NaN}', b'{"schema_version":1}'],
)
def test_malformed_json(raw: bytes) -> None:
    for decode in (decode_project, decode_event):
        with pytest.raises(CorruptDataError):
            decode(raw)


@pytest.mark.parametrize(
    "patch",
    [
        {"at": "2026-12-29T15:00:00"},
        {"at": "2026-12-29T15:00:00-05:00"},
        {"at": "2026-13-29T15:00:00Z"},
        {"at": 1234},
        {"at": "2026-12-29T15:00:00.1234567Z"},
        {"author": ""},
        {"changes": {"kind": "desconocido"}},
        {"parents": ["../a"]},
        {"op": "delete"},
        {"other": True},
    ],
)
def test_revalidate_event(sample_event: MemoryEvent, patch: dict[str, object]) -> None:
    data = json.loads(encode_event(sample_event))
    with pytest.raises(CorruptDataError):
        decode_event(json.dumps({**data, **patch}).encode())


def test_missing_version_is_not_defaulted() -> None:
    with pytest.raises(CorruptDataError):
        decode_project(b'{"project_id":"tienda","name":"Tienda","language":"es"}')


def test_unknown_schemas(sample_event: MemoryEvent) -> None:
    manifest = encode_project(Project("tienda", "Tienda", "es"))
    for decode, raw in [(decode_project, manifest), (decode_event, encode_event(sample_event))]:
        data = json.loads(raw)
        data["schema_version"] = 2
        with pytest.raises(UnsupportedSchemaError):
            decode(json.dumps(data).encode())
