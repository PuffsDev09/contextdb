"""Punto de entrada común del ejecutable editable y de python -m contextdb."""

import os
import sys
from collections.abc import Sequence
from importlib.metadata import version


def _requested_format(argv: Sequence[str]) -> str:
    if "--json" in argv or "--format=json" in argv:
        return "json"
    if "--format" in argv and argv[argv.index("--format") + 1:][:1] == ["json"]:
        return "json"
    return os.environ.get("CONTEXTDB_OUTPUT", "text")


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if args == ["--version"]:
        print(f"contextdb {version('contextdb')}")
        return 0

    from .parser import HelpRequested, parse

    output = _requested_format(args)
    command = "contextdb"
    try:
        from .output import emit
        options = parse(args)
        output = "json" if getattr(options, "json", False) else getattr(options, "output", output)
        if getattr(options, "version", False):
            return emit("version", output=output, result=version("contextdb"))
        command = " ".join(filter(None, (options.group, getattr(options, "action", None))))

        from contextdb.config.local import ConfigError, initialize, load_settings

        from .commands import execute
        from .composition import compose, diagnose

        try:
            settings = load_settings(vars(options))
        except ConfigError as error:
            if command != "doctor":
                raise
            return emit(command, output=output, result=diagnose(None, version("contextdb"), str(error)),
                        error=error)
        output = options.output = "json" if getattr(options, "json", False) else settings.output
        if command == "config show":
            result = {"home": settings.home, "config_file": settings.file,
                      "configured": settings.file.is_file(), **settings.values()}
            return emit(command, output=output, result=result)
        if command == "doctor":
            checks = diagnose(settings, version("contextdb"))
            return emit(command, output=output, result=checks)
        if command != "init" and not settings.file.is_file():
            raise ConfigError("Falta config.toml. Ejecuta contextdb init.")
        if command == "init":
            if settings.file.is_file():
                existing = load_settings({"home": str(settings.home)}, {})
                if settings != existing:
                    raise ConfigError(
                        "Ya hay otra configuración. Usa config show o elige otro perfil con --home."
                    )
            created = initialize(settings)
        session = compose(settings, transfer=command in ("project export", "project import"))
        if command == "init":
            status = session.run_write(session.app.initialize_projection, audit=True)
            return emit(command, output=output, result={
                "created": created, "config_file": settings.file, **settings.values(), "index": status,
            })
        result = execute(options, session)
        warnings = ()
        if command in ("memory list", "index refresh") and not session.verified():
            warnings = ("Índice sin verificar. Lecturas desde originales hasta index recover.",)
        return emit(command, output=output, result=result, warnings=warnings)
    except HelpRequested as help_text:
        if output == "json":
            return emit("help", output=output, result=str(help_text))
        print(str(help_text), end="")
        return 0
    except KeyboardInterrupt:
        return emit(command, output=output, error=InterruptedError("Operación interrumpida."))
    except Exception as error:
        return emit(command, output=output, error=error)
