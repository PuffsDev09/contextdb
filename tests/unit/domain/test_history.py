from dataclasses import FrozenInstanceError, replace
from datetime import timedelta

import pytest

from contextdb.domain.errors import (
    BranchConflictError,
    DuplicateEventError,
    InvalidEventError,
    VersionConflictError,
)
from contextdb.domain.history import append_event, apply_event, rebuild_memory
from contextdb.domain.models import (
    MemoryEvent,
    MemoryKind,
    MemoryLevel,
    MemoryStatus,
    Operation,
)


def test_create_and_apply_schema_examples(created: MemoryEvent, updated: MemoryEvent) -> None:
    initial = append_event([], created)
    assert initial.reference == created.reference
    assert initial.version == "evt-001"
    assert initial.content == "Envío gratuito desde S/ 150 inclusive."
    assert initial.summary == "Envío gratis ≥ S/ 150."
    assert initial.kind is MemoryKind.DECISION
    assert initial.level is MemoryLevel.L2
    assert initial.status is MemoryStatus.ACTIVE

    current = append_event([created], updated, expected_version=initial.version)
    assert current == apply_event(initial, updated)
    assert current.content == "Envío gratuito desde S/ 180 inclusive."
    assert current.summary == "Envío gratis ≥ S/ 180."
    assert (current.kind, current.level, current.status) == (initial.kind, initial.level, initial.status)
    assert current.reference == updated.reference
    assert (current.at, current.source, current.author) == (updated.at, updated.source, updated.author)
    with pytest.raises(FrozenInstanceError):
        current.content = "Otro texto"


def test_partial_update_and_summary_invalidation(created: MemoryEvent, updated: MemoryEvent) -> None:
    current = apply_event(None, created)
    changed = apply_event(current, replace(updated, changes={"content": "Nuevo límite"}))
    assert changed.summary is None
    assert current.summary == created.changes["summary"]

    for patch in ({"level": "L1"}, {"content": current.content}):
        result = apply_event(current, replace(updated, changes=patch))
        assert result.summary == current.summary
        assert result.content == current.content
    cleared = apply_event(current, replace(updated, changes={"summary": None}))
    assert cleared.summary is None


def test_archive_and_restore(created: MemoryEvent, updated: MemoryEvent) -> None:
    archive = replace(updated, event_id="arch", parents=("evt-002",), op=Operation.ARCHIVE, changes={})
    restore = replace(
        archive, event_id="back", parents=("arch",), op=Operation.RESTORE, changes={"status": "active"}
    )
    history = [created, updated, archive, restore]
    before = rebuild_memory(history, event_id=updated.event_id)
    archived = rebuild_memory(history, event_id="arch")
    restored = rebuild_memory(history)
    assert archived.status is MemoryStatus.ARCHIVED
    assert restored.status is MemoryStatus.ACTIVE
    assert restored.content == archived.content == before.content
    assert restored.summary == before.summary
    assert restored.version == "back"
    assert rebuild_memory(history, event_id="evt-001").content == created.changes["content"]
    with pytest.raises(InvalidEventError):
        replace(archive, changes={"status": "active"})
    with pytest.raises(InvalidEventError):
        apply_event(archived, replace(restore, changes={"level": "L0"}))


def test_restore_chosen_values(created: MemoryEvent, updated: MemoryEvent) -> None:
    restore = replace(
        updated, event_id="back", parents=("evt-002",), op=Operation.RESTORE, changes=created.changes
    )
    restored = rebuild_memory([restore, updated, created])
    assert restored.content == created.changes["content"]
    assert restored.summary == created.changes["summary"]
    assert restored.version == "back"


def test_versions_and_retries(created: MemoryEvent, updated: MemoryEvent) -> None:
    history = [created, updated]
    assert append_event(history, created) == apply_event(None, created)
    assert append_event(history, updated, expected_version="evt-001") == rebuild_memory(history)
    assert rebuild_memory([created, updated, updated]) == rebuild_memory(history)
    assert history == [created, updated]

    stale = replace(updated, event_id="stale")
    with pytest.raises(VersionConflictError) as conflict:
        append_event(history, stale, expected_version="evt-001")
    assert conflict.value.current == "evt-002"
    with pytest.raises(VersionConflictError):
        append_event(history, stale, expected_version="evt-002")
    with pytest.raises(VersionConflictError):
        append_event([created], updated)
    with pytest.raises(VersionConflictError):
        append_event([], created, expected_version="other")


def test_id_reuse(created: MemoryEvent, updated: MemoryEvent) -> None:
    altered = replace(updated, author="otro")
    with pytest.raises(DuplicateEventError):
        append_event([created, updated], altered, expected_version="evt-001")
    with pytest.raises(DuplicateEventError):
        rebuild_memory([created, updated, altered])


def test_order_follows_parents(created: MemoryEvent, updated: MemoryEvent) -> None:
    early = replace(updated, at=created.at - timedelta(days=3))
    later = replace(early, event_id="a", parents=(early.event_id,), changes={"level": "L1"})
    result = rebuild_memory([later, early, created])
    assert result.version == "a"
    assert result.level is MemoryLevel.L1
    assert result.content == updated.changes["content"]
    assert rebuild_memory([later, early, created], event_id=early.event_id).level is MemoryLevel.L2


def test_invalid_history(created: MemoryEvent, updated: MemoryEvent) -> None:
    other_root = replace(created, event_id="other")
    for history in ([], [updated], [created, other_root], [created, replace(updated, parents=("x",))]):
        with pytest.raises(InvalidEventError):
            rebuild_memory(history)
    with pytest.raises(InvalidEventError):
        rebuild_memory([created], event_id="unknown")
    with pytest.raises(InvalidEventError):
        apply_event(None, updated)
    with pytest.raises(InvalidEventError):
        apply_event(apply_event(None, created), other_root)


def test_cycle(created: MemoryEvent, updated: MemoryEvent) -> None:
    cyclic = replace(updated, parents=("cycle",))
    other = replace(updated, event_id="cycle", parents=(cyclic.event_id,))
    with pytest.raises(InvalidEventError, match="Ciclo"):
        rebuild_memory([created, cyclic, other])


@pytest.mark.parametrize("field", ["project_id", "memory_id"])
def test_isolation(created: MemoryEvent, updated: MemoryEvent, field: str) -> None:
    foreign = replace(updated, **{field: "otro"})
    with pytest.raises(InvalidEventError):
        rebuild_memory([created, foreign])
    with pytest.raises(InvalidEventError):
        append_event([created], foreign, expected_version=created.event_id)
    with pytest.raises(InvalidEventError):
        apply_event(apply_event(None, created), foreign)
    assert rebuild_memory([replace(created, **{field: "otro"}), foreign]).reference == foreign.reference


def test_explicit_resolution(created: MemoryEvent, updated: MemoryEvent) -> None:
    competing = replace(updated, event_id="other", changes={"content": "Envío gratis desde S/ 200."})
    history = [updated, competing, created]
    with pytest.raises(BranchConflictError) as conflict:
        rebuild_memory(history)
    assert conflict.value.tips == {"evt-002", "other"}
    assert rebuild_memory(history, event_id="other").content == competing.changes["content"]
    assert rebuild_memory(history, event_id="evt-002").content == updated.changes["content"]

    next_event = replace(updated, event_id="next", parents=("evt-002",))
    with pytest.raises(BranchConflictError):
        append_event(history, next_event, expected_version="evt-002")
    with pytest.raises(InvalidEventError):
        replace(next_event, op=Operation.RESOLVE, parents=("evt-002", "other"))

    resolution = replace(
        created,
        event_id="resolved",
        parents=("other", "evt-002"),
        op=Operation.RESOLVE,
        changes={"kind": "decision", "level": "L2", "status": "active", **competing.changes},
    )
    result = append_event(history, resolution)
    assert result.content == competing.changes["content"]
    assert result.summary is None
    assert result.version == "resolved"
    assert rebuild_memory([resolution, *history]) == result
    assert append_event([*history, resolution], resolution) == result
    following = replace(next_event, parents=("resolved",), changes={"status": "done"})
    assert rebuild_memory([following, resolution, *history]).status is MemoryStatus.DONE

    third = replace(competing, event_id="third")
    with pytest.raises(BranchConflictError) as partial:
        append_event([*history, third], resolution)
    assert partial.value.tips == {"evt-002", "other", "third"}
    with pytest.raises(BranchConflictError):
        rebuild_memory([*history, resolution, third])
    stale = replace(resolution, parents=("evt-001", "other"))
    with pytest.raises(InvalidEventError):
        rebuild_memory([*history, stale])


def test_late_branch_requires_another_resolution(created: MemoryEvent, updated: MemoryEvent) -> None:
    competing = replace(updated, event_id="other", changes={"level": "L3"})
    first = replace(
        created, op=Operation.RESOLVE, event_id="first", parents=("evt-002", "other")
    )
    late = replace(updated, event_id="late", parents=("other",), changes={"status": "proposed"})
    history = [late, first, created, competing, updated]
    with pytest.raises(BranchConflictError) as conflict:
        rebuild_memory(history)
    assert conflict.value.tips == {"first", "late"}
    assert rebuild_memory(history, event_id="late").status is MemoryStatus.PROPOSED

    final = replace(first, event_id="final", parents=("late", "first"))
    chosen = append_event(history, final)
    assert rebuild_memory([final, *history]) == chosen
    assert chosen.version == "final"
    assert append_event([final, *history], first).version == "first"


def test_resolution_with_three_tips(created: MemoryEvent, updated: MemoryEvent) -> None:
    branches = [replace(updated, event_id=key) for key in ("a", "b", "c")]
    resolution = replace(created, op=Operation.RESOLVE, event_id="end", parents=("b", "c", "a"))
    history = [created, *branches]
    assert append_event(history, resolution) == rebuild_memory([resolution, *history])
    with pytest.raises(InvalidEventError):
        append_event(history, resolution, expected_version="a")
    with pytest.raises(InvalidEventError):
        append_event([created, updated], resolution)
