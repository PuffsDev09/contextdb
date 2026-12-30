from datetime import UTC, datetime

import pytest

from contextdb.domain.models import MemoryEvent, Operation


@pytest.fixture
def sample_event() -> MemoryEvent:
    return MemoryEvent(
        schema_version=1,
        project_id="tienda",
        memory_id="envio-gratis",
        event_id="evt-001",
        parents=(),
        op=Operation.CREATE,
        at=datetime(2026, 12, 29, 15, tzinfo=UTC),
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
