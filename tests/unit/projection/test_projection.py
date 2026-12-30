import pytest

from contextdb.ports.projection import IndexedMemory, MemoryQuery


@pytest.mark.parametrize(
    "fields", [{"offset": -1}, {"limit": 0}, {"limit": 2**63}, {"offset": True}, {"limit": 1.5},
               {"active_only": "false"}],
)
def test_invalid_pagination_or_mode(fields: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        MemoryQuery(**fields)


def test_conflict_has_no_selected_version() -> None:
    record = IndexedMemory("tienda", "tarifa", None, ("a", "b"))
    assert record.conflicted
    assert record.version is None
    assert record.tips == ("a", "b")
