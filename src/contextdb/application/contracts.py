"""Entradas estables entre reintentos y resultados independientes del transporte."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from contextdb.domain.errors import DomainError, ValidationError
from contextdb.ports.projection import ProjectionError
from contextdb.ports.storage import StorageError


class ApprovalRequiredError(ValidationError):
    """La operación requiere la confirmación explícita de un usuario autorizado."""


@dataclass(frozen=True, slots=True)
class Actor:
    """La interfaz de confianza inyecta la identidad y los permisos de la sesión."""

    author: str
    is_ai: bool
    can_confirm: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.author, str) or not self.author.strip():
            raise ValidationError("Se requiere un autor.")
        if type(self.is_ai) is not bool or type(self.can_confirm) is not bool:
            raise ValidationError("El origen y el permiso de confirmación deben ser booleanos.")

    def require_confirmation(self) -> None:
        if self.is_ai or not self.can_confirm:
            raise ApprovalRequiredError("Se requiere la confirmación de un usuario autorizado.")


@dataclass(frozen=True, slots=True)
class EventMetadata:
    """El cliente vuelve a enviar estos mismos tres campos al reintentar."""

    event_id: str
    at: datetime
    source: str


class Consistency(StrEnum):
    """ORDINARY admite el último índice conocido. CURRENT lee los originales disponibles."""

    ORDINARY = "ordinary"
    CURRENT = "current"


class Indexing(StrEnum):
    INDEXED = "indexed"
    PENDING = "pending"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class WriteResult[T]:
    """Solo se devuelve tras persistir. Un fallo previo se comunica con la excepción del puerto."""

    value: T
    indexing: Indexing
    index_error: ProjectionError | StorageError | DomainError | None = None

    @property
    def persisted(self) -> bool:
        return True

    @property
    def needs_recovery(self) -> bool:
        return self.indexing != Indexing.INDEXED
