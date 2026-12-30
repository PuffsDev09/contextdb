"""Traducción de argumentos a llamadas de aplicación. No escribe archivos del dominio."""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from contextdb.adapters.storage.local import checked_path
from contextdb.application import (
    ApprovalRequiredError, Consistency, EventMetadata, WriteResult,
)
from contextdb.domain.errors import DuplicateEventError, ValidationError
from contextdb.domain.models import (
    Memory, MemoryKind, MemoryLevel, MemoryStatus, Project, validate_id,
)
from contextdb.ports.projection import MemoryQuery
from contextdb.ports.storage import StorageNotFoundError

from .composition import Session
from .parser import UsageError


def _confirm(args: argparse.Namespace, session: Session) -> None:
    session.actor.require_confirmation()
    if getattr(args, "confirm", False):
        return
    if args.output == "json":
        raise ApprovalRequiredError("Confirma la operación con --confirm en una consola autorizada.")
    print(f"Confirma {args.action} en {args.project_id}. Escribe CONFIRMAR: ", end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().strip() != "CONFIRMAR":
        raise ApprovalRequiredError("Operación cancelada.")


def _metadata(args: argparse.Namespace, session: Session) -> EventMetadata:
    event_id = getattr(args, "event_id", uuid4().hex)
    validate_id(event_id)
    original = None
    if hasattr(args, "event_id"):
        try:
            history = session.app.get_history(args.project_id, args.memory_id)
        except StorageNotFoundError:
            history = ()
        original = next((event for event in history if event.event_id == event_id), None)
        if original and original.author != session.actor.author:
            raise DuplicateEventError("Otro autor ya utilizó el ID del evento.")
    if hasattr(args, "at"):
        try:
            stamp = datetime.fromisoformat(args.at)
        except ValueError as error:
            raise UsageError("--at requiere una fecha y hora ISO 8601 UTC.") from error
    else:
        stamp = original.at if original else datetime.now(UTC)
    source = getattr(args, "source", original.source if original else "manual")
    return EventMetadata(event_id, stamp, source)


def _changes(args: argparse.Namespace) -> dict[str, str | None]:
    result = {
        key: getattr(args, key) for key in ("kind", "level", "status", "content", "summary")
        if getattr(args, key, None) is not None
    }
    if getattr(args, "clear_summary", False):
        result["summary"] = None
    return result


def _save_memory(args: argparse.Namespace, session: Session) -> WriteResult[Memory]:
    app = session.app
    args.memory_id = getattr(args, "memory_id", uuid4().hex)
    validate_id(args.memory_id)
    if args.action in ("resolve", "approve"):
        _confirm(args, session)
    event = _metadata(args, session)
    key = (args.project_id, args.memory_id)
    changes = _changes(args)
    if args.action == "add":
        changes.setdefault("kind", MemoryKind.KNOWLEDGE)
        changes.setdefault("level", MemoryLevel.L2)
        changes.setdefault("status", MemoryStatus.PROPOSED)
        return app.create_memory(*key, event, changes)
    if args.action == "resolve":
        if args.choose not in args.tip:
            raise UsageError("La elección --choose debe ser una de las puntas indicadas con --tip.")
        choice = app.get_memory(*key, event_id=args.choose)
        state = {name: getattr(choice, name) for name in ("kind", "level", "status", "content", "summary")}
        return app.resolve_conflict(*key, event, state, tips=tuple(sorted(args.tip)))
    version = args.expected_version
    if args.action == "archive":
        return app.archive_memory(*key, event, expected_version=version)
    if args.action == "restore":
        changes.setdefault("status", MemoryStatus.ACTIVE)
        return app.restore_memory(*key, event, changes, expected_version=version)
    if args.action == "approve":
        proposal = app.get_memory(*key, event_id=version)
        if proposal.status != MemoryStatus.PROPOSED:
            raise ValidationError("Solo se puede aprobar una versión propuesta.")
        return app.update_memory(
            *key, event, {"status": MemoryStatus.ACTIVE}, expected_version=version, confirm=True
        )
    if not changes:
        raise UsageError("Indica al menos un campo que modificar.")
    return app.update_memory(*key, event, changes, expected_version=version)


def _markdown(filename: str) -> str:
    candidate = Path(filename)
    if ".." in candidate.parts or candidate.suffix.lower() != ".md":
        raise UsageError("Indica explícitamente un archivo local .md sin '..'.")
    path = candidate.absolute()
    if path.drive.startswith("\\\\") or ":" in path.name:
        raise UsageError("Se requiere un archivo Markdown local.")
    checked_path(path.parent, path)
    if not path.is_file():
        raise StorageNotFoundError(f"No se encuentra el documento {path}.")
    try:
        # No convertir CRLF ni quitar el salto final: la fuente es inmutable.
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise UsageError("El archivo Markdown debe estar codificado en UTF-8.") from error


_MEMORY_WRITES = {"add", "update", "archive", "restore", "resolve", "approve"}


def execute(args: argparse.Namespace, session: Session) -> object:
    group, action = args.group, args.action
    app = session.app
    if group == "index":
        if action == "status":
            return session.run_write(app.projection_status, audit=True)
        if action == "refresh":
            session.run_write(lambda: app.refresh_memory(args.project_id, args.memory_id))
            return {"project_id": args.project_id, "memory_id": args.memory_id, "refreshed": True}
        operation = app.rebuild_projection if action == "rebuild" else app.recover_projection
        return session.run_write(operation, audit=True)

    if group == "project" and action == "list":
        return app.list_projects()
    project = args.project_id
    validate_id(project)
    if group == "project":
        if action == "show":
            return app.get_project(project)
        if action == "export":
            return app.export_project(project)
        if action == "import":
            _confirm(args, session)
            return session.run_write(lambda: app.import_project(project))
        manifest = Project(project, getattr(args, "name", project), args.language)
        return session.run_write(lambda: app.create_project(manifest))

    if group == "source":
        if action == "list":
            return app.list_sources(project)
        if action == "show":
            return {"project_id": project, "source_id": args.source_id,
                    "markdown": app.get_source(project, args.source_id)}
        validate_id(args.source_id)
        markdown = _markdown(args.file)
        return session.run_write(lambda: app.save_source(project, args.source_id, markdown))

    if action in _MEMORY_WRITES:
        return session.run_write(lambda: _save_memory(args, session))
    if action == "history":
        return app.get_history(project, args.memory_id)
    current = getattr(args, "current", False) or not session.verified()
    consistency = Consistency.CURRENT if current else Consistency.ORDINARY
    if action == "show":
        return app.get_memory(
            project, args.memory_id, event_id=getattr(args, "version_id", None), consistency=consistency
        )
    query = MemoryQuery(
        kind=getattr(args, "kind", None), level=getattr(args, "level", None),
        status=getattr(args, "status", None), active_only=getattr(args, "active_only", False),
        limit=args.limit, offset=args.offset,
    )
    return app.list_memories(project, query, consistency=consistency)
