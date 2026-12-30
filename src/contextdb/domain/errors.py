class DomainError(Exception):
    """Error de las reglas de ContextDB."""


class ValidationError(DomainError):
    """Un valor incumple el contrato del dominio."""


class UnsupportedSchemaError(ValidationError):
    """El formato requiere otra versión del esquema."""


class InvalidEventError(ValidationError):
    """El evento o sus relaciones son inválidos."""


class DuplicateEventError(InvalidEventError):
    """Un identificador ya pertenece a otro evento."""


class VersionConflictError(DomainError):
    """La escritura parte de una versión obsoleta."""

    def __init__(self, expected: str | None, current: str | None) -> None:
        self.expected = expected
        self.current = current
        super().__init__(f"Versión esperada {expected!r}, versión actual {current!r}.")


class BranchConflictError(DomainError):
    """El historial requiere una elección explícita entre ramas."""

    def __init__(self, tips: frozenset[str]) -> None:
        self.tips = tips
        super().__init__(f"Se requiere resolve para las puntas {sorted(tips)}.")
