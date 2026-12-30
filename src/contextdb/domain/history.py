from collections.abc import Iterable
from graphlib import CycleError, TopologicalSorter

from .errors import (
    BranchConflictError,
    DuplicateEventError,
    InvalidEventError,
    VersionConflictError,
)
from .models import Memory, MemoryEvent, MemoryStatus, Operation


def _check_identity(first: MemoryEvent | Memory, event: MemoryEvent) -> None:
    reference = first.reference
    if (reference.project_id, reference.memory_id) != (event.project_id, event.memory_id):
        raise InvalidEventError("El evento pertenece a otro proyecto o memoria.")


def _materialize(event: MemoryEvent, previous: Memory | None = None) -> Memory:
    fields = dict(event.changes)
    if previous is not None:
        if event.op == Operation.RESTORE and previous.status == MemoryStatus.ARCHIVED:
            if fields.get("status", MemoryStatus.ARCHIVED) == MemoryStatus.ARCHIVED:
                raise InvalidEventError("Para restaurar una memoria archivada elige otro estado.")

        if fields.get("content", previous.content) != previous.content:
            fields.setdefault("summary", None)
        fields.setdefault("kind", previous.kind)
        fields.setdefault("level", previous.level)
        fields.setdefault("status", previous.status)
        fields.setdefault("content", previous.content)
        fields.setdefault("summary", previous.summary)
    if event.op == Operation.ARCHIVE:
        fields["status"] = MemoryStatus.ARCHIVED

    return Memory(
        reference=event.reference,
        at=event.at,
        author=event.author,
        source=event.source,
        **fields,
    )


def apply_event(current: Memory | None, event: MemoryEvent) -> Memory:
    """Aplica un paso lineal. Para reintentos y conflictos se necesita el historial."""
    if current is None:
        if event.op != Operation.CREATE:
            raise InvalidEventError("La memoria debe comenzar con create.")
    else:
        _check_identity(current, event)
        if event.op in (Operation.CREATE, Operation.RESOLVE):
            raise InvalidEventError("Se esperaba un evento de un solo padre.")
        if event.parents[0] != current.version:
            raise VersionConflictError(event.parents[0], current.version)
    return _materialize(event, current)


def _index_events(events: Iterable[MemoryEvent]) -> dict[str, MemoryEvent]:
    index: dict[str, MemoryEvent] = {}
    first: MemoryEvent | None = None
    for event in events:
        if first is None:
            first = event
        else:
            _check_identity(first, event)
        existing = index.setdefault(event.event_id, event)
        if existing != event:
            raise DuplicateEventError(f"El ID {event.event_id} identifica eventos distintos.")
    return index


def _check_resolution(event: MemoryEvent, index: dict[str, MemoryEvent]) -> None:
    # Ninguna punta elegida puede ser antepasada de otra punta de la resolución.
    parents = set(event.parents)
    pending = list(parents)
    visited: set[str] = set()
    while pending:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        for ancestor in index[current].parents:
            if ancestor in parents:
                raise InvalidEventError("resolve incluye una versión ya sustituida.")
            pending.append(ancestor)


def _replay(index: dict[str, MemoryEvent]) -> tuple[dict[str, Memory], frozenset[str]]:
    graph = {key: event.parents for key, event in index.items()}
    referenced = {parent for parents in graph.values() for parent in parents}
    missing = referenced - index.keys()
    if missing:
        raise InvalidEventError(f"Faltan padres: {sorted(missing)}.")
    try:
        order = tuple(TopologicalSorter(graph).static_order())
    except CycleError as error:
        raise InvalidEventError("Ciclo en el historial.") from error

    if sum(event.op == Operation.CREATE for event in index.values()) != 1:
        raise InvalidEventError("El historial requiere un único create.")

    states: dict[str, Memory] = {}
    for event_id in order:
        event = index[event_id]
        if event.op == Operation.RESOLVE:
            _check_resolution(event, index)
            # El estado completo evita heredar valores de una rama arbitraria.
            states[event_id] = _materialize(event)
        else:
            parent = states[event.parents[0]] if event.parents else None
            states[event_id] = apply_event(parent, event)
    return states, frozenset(index.keys() - referenced)


def ordered_history(events: Iterable[MemoryEvent]) -> tuple[MemoryEvent, ...]:
    """Valida el grafo y conserva todas las ramas en orden de dependencia."""
    index = _index_events(events)
    states, _ = _replay(index)
    return tuple(index[event_id] for event_id in states)


def rebuild_memory(events: Iterable[MemoryEvent], *, event_id: str | None = None) -> Memory:
    """Proyecta una versión histórica o exige una única punta para la lectura actual."""
    states, tips = _replay(_index_events(events))
    if event_id is not None:
        if event_id not in states:
            raise InvalidEventError(f"Versión desconocida: {event_id}.")
        return states[event_id]
    if len(tips) != 1:
        raise BranchConflictError(tips)
    return states[next(iter(tips))]


def append_event(
    history: Iterable[MemoryEvent],
    event: MemoryEvent,
    *,
    expected_version: str | None = None,
) -> Memory:
    """Valida una escritura y devuelve su versión sin modificar el historial recibido."""
    index = _index_events(history)
    if not index:
        if expected_version is not None:
            raise VersionConflictError(expected_version, None)
        return apply_event(None, event)

    _check_identity(next(iter(index.values())), event)
    existing = index.get(event.event_id)
    if existing is not None and existing != event:
        raise DuplicateEventError(f"El ID {event.event_id} identifica eventos distintos.")

    states, tips = _replay(index)
    if existing is not None:
        return states[event.event_id]
    if event.op == Operation.RESOLVE:
        if expected_version is not None or len(tips) < 2:
            raise InvalidEventError("resolve requiere varias puntas como versión esperada.")
        if set(event.parents) != tips:
            raise BranchConflictError(tips)
        return _materialize(event)

    if len(tips) != 1:
        raise BranchConflictError(tips)
    current = states[next(iter(tips))]
    if expected_version != current.version:
        raise VersionConflictError(expected_version, current.version)
    return apply_event(current, event)
