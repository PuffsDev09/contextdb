from datetime import datetime

import pytest

from contextdb.domain.models import MemoryEvent, Operation


@pytest.fixture
def created() -> MemoryEvent:
    return MemoryEvent(
        schema_version=1,
        project_id="tienda",
        memory_id="envio-gratis",
        event_id="evt-001",
        parents=(),
        op=Operation.CREATE,
        at=datetime.fromisoformat("2026-12-29T15:00:00Z"),
        author="usuario",
        source="entrada-manual-001",
        changes={
            "kind": "decision",
            "level": "L2",
            "status": "active",
            "content": "Envío gratuito desde S/ 150 inclusive.",
            "summary": "Envío gratis ≥ S/ 150.",
        },
    )


@pytest.fixture
def updated() -> MemoryEvent:
    return MemoryEvent(
        schema_version=1,
        project_id="tienda",
        memory_id="envio-gratis",
        event_id="evt-002",
        parents=("evt-001",),
        op=Operation.UPDATE,
        at=datetime.fromisoformat("2026-12-29T16:00:00Z"),
        author="usuario",
        source="entrada-manual-002",
        changes={
            "content": "Envío gratuito desde S/ 180 inclusive.",
            "summary": "Envío gratis ≥ S/ 180.",
        },
    )
