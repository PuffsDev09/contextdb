"""Lectura desde originales con el mismo orden, filtros y páginas del puerto Projection."""

from collections.abc import Iterator
from itertools import islice

from contextdb.domain.errors import BranchConflictError
from contextdb.domain.models import MemoryStatus
from contextdb.ports.projection import IndexedMemory, MemoryQuery
from contextdb.ports.storage import MemoryStore


def _matches(record: IndexedMemory, query: MemoryQuery) -> bool:
    state = record.memory
    if state is None:
        # Sin estado elegido, una rama no puede satisfacer filtros de estado.
        return not query.active_only and all(
            value is None for value in (query.kind, query.level, query.status)
        )
    return (
        (not query.active_only or state.status == MemoryStatus.ACTIVE)
        and (query.kind is None or state.kind == query.kind)
        and (query.level is None or state.level == query.level)
        and (query.status is None or state.status == query.status)
    )


def original_page(
    store: MemoryStore, project_id: str, query: MemoryQuery
) -> tuple[IndexedMemory, ...]:
    def records() -> Iterator[IndexedMemory]:
        for memory_id in sorted(store.list_memory_ids(project_id)):
            try:
                state = store.get_memory(project_id, memory_id)
                row = IndexedMemory(project_id, memory_id, state, (state.version,))
            except BranchConflictError as conflict:
                row = IndexedMemory(project_id, memory_id, None, tuple(sorted(conflict.tips)))
            if _matches(row, query):
                yield row

    # Dos cortes evitan sumar dos enteros válidos que juntos excedan el límite de islice.
    page = islice(records(), query.offset, None)
    return tuple(islice(page, query.limit))
