
"""Casos de uso locales. Las interfaces componen el servicio con los puertos autorizados."""

from .contracts import Actor, ApprovalRequiredError, Consistency, EventMetadata, Indexing, WriteResult
from .service import ContextDB

__all__ = [
    "Actor", "ApprovalRequiredError", "Consistency", "ContextDB", "EventMetadata",
    "Indexing", "WriteResult",
]
