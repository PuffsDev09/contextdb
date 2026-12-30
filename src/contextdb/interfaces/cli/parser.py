"""Gramática de la interfaz local. No abre almacenes ni carga SQLite."""

import argparse
from collections.abc import Sequence


class UsageError(Exception):
    pass


class HelpRequested(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def __init__(self, **kwargs: object) -> None:
        super().__init__(
            allow_abbrev=False, add_help=False, argument_default=argparse.SUPPRESS, **kwargs
        )
        self._positionals.title = "Argumentos"
        self._optionals.title = "Opciones"
        self.add_argument("-h", "--help", action="help", help="Muestra esta ayuda y termina.")
        self.add_argument("--version", action="store_true", help="Muestra la versión del programa.")
        self.add_argument("--home", metavar="DIR", help="Directorio de configuración de esta sesión.")
        self.add_argument("--memory-root", "--root", metavar="DIR", help="Raíz con projects/.")
        self.add_argument("--sqlite-path", metavar="BASE", help="Ruta de la base SQLite local.")
        self.add_argument("--exchange-root", metavar="DIR", help="Raíz portable autorizada.")
        output = self.add_mutually_exclusive_group()
        output.add_argument("--json", action="store_true",
                            help="Emite un único objeto JSON UTF-8.")
        output.add_argument("--format", dest="output", choices=("text", "json"),
                            help="Selecciona el formato de salida.")

    def format_help(self) -> str:
        return super().format_help().replace("usage:", "Uso:").replace("options:", "Opciones:")

    def print_help(self, file: object = None) -> None:
        raise HelpRequested(self.format_help())

    def error(self, message: str) -> None:
        for src, target in (
            ("unrecognized arguments", "argumentos desconocidos"),
            ("invalid choice", "valor inválido"), ("choose from", "elige entre"),
            ("the following arguments are required", "faltan argumentos requeridos"),
            ("expected one argument", "se requiere un valor"),
            ("invalid int value", "se requiere un entero"),
            ("not allowed with argument", "incompatible con"),
            ("argument ", "argumento "),
        ):
            message = message.replace(src, target)
        raise UsageError(f"{self.prog}: {message}")


def _commands(parent: Parser, key: str, choices: dict[str, str]) -> dict[str, Parser]:
    subs = parent.add_subparsers(dest=key, title="Comandos", metavar="COMANDO")
    return {
        name: subs.add_parser(name, help=description, description=description)
        for name, description in choices.items()
    }


def _filters(parser: Parser) -> None:
    from contextdb.domain.models import MemoryKind, MemoryLevel, MemoryStatus

    parser.add_argument("--kind", choices=list(MemoryKind), help="Tipo de memoria.")
    parser.add_argument("--level", choices=list(MemoryLevel), help="Nivel de memoria.")
    parser.add_argument("--status", choices=list(MemoryStatus), help="Estado de la memoria.")


def _memories(parent: Parser) -> None:
    commands = _commands(parent, "action", {
        "add": "Registra una memoria. Las instrucciones y decisiones se proponen por defecto.",
        "show": "Consulta el estado actual o una versión histórica.",
        "list": "Lista memorias por ID con filtros y paginación.",
        "update": "Actualiza únicamente los campos indicados.",
        "archive": "Archiva sin eliminar el historial.",
        "restore": "Restaura aplicando el estado elegido.",
        "history": "Lee los eventos en orden de dependencia.",
        "resolve": "Elige una rama vigente y especifica todas las puntas del conflicto.",
        "approve": "Confirma expresamente una propuesta vigente desde una consola autorizada.",
    })
    for name, cmd in commands.items():
        cmd.add_argument("project_id", help="Identificador del proyecto.")
        if name != "list":
            cmd.add_argument("--memory-id", required=name != "add", help="ID de memoria (automático al crear).")
        if name in ("show", "list"):
            cmd.add_argument("--current", action="store_true", help="Lee directamente los originales.")
        if name in ("add", "update", "restore", "list"):
            _filters(cmd)
        if name in ("add", "update", "restore"):
            cmd.add_argument("--content", required=name == "add", help="Texto completo del registro.")
            summary = cmd.add_mutually_exclusive_group()
            summary.add_argument("--summary", help="Resumen de la versión.")
            summary.add_argument("--clear-summary", action="store_true", help="Retira el resumen.")
        if name not in ("show", "list", "history"):
            cmd.add_argument("--event-id", help="ID del evento. Conservarlo al reintentar.")
            cmd.add_argument("--at", help="Instante ISO 8601 UTC del evento. Por defecto, ahora.")
            cmd.add_argument("--source", help="Origen de los datos (por defecto, manual).")
            if name not in ("resolve", "add"):
                cmd.add_argument("--expected-version", required=True, help="ID vigente que se quiere cambiar.")

    commands["show"].add_argument("--version-id", help="ID de la versión histórica solicitada.")
    page = commands["list"]
    page.add_argument("--active-only", action="store_true", help="Solo activas verificadas, sin conflictos.")
    page.add_argument("--limit", type=int, default=100, help="Máximo de resultados (100).")
    page.add_argument("--offset", type=int, default=0, help="Resultados iniciales que se omiten (0).")
    resolve = commands["resolve"]
    resolve.add_argument("--tip", action="append", required=True, help="Repetir una vez por cada punta.")
    resolve.add_argument("--choose", required=True, help="ID de la punta cuyo estado completo se elige.")
    for name in ("approve", "resolve"):
        _confirmation(commands[name])


def _confirmation(parser: Parser) -> None:
    parser.add_argument("--confirm", action="store_true",
                        help="Confirma esta operación en la sesión local autorizada.")


def build_parser() -> Parser:
    parser = Parser(prog="contextdb", description="ContextDB administra la memoria local de proyectos.")
    groups = _commands(parser, "group", {
        "init": "Prepara las rutas y guarda una configuración nueva o reutiliza la existente.",
        "config": "Consulta la configuración local.",
        "doctor": "Comprueba el entorno y las rutas sin reparar datos.",
        "project": "Administra proyectos y directorios portables.",
        "memory": "Registra y consulta memorias versionadas.",
        "source": "Gestiona documentos Markdown inmutables.",
        "index": "Inspecciona o recupera la proyección local.",
    })
    _commands(groups["config"], "action", {"show": "Muestra las rutas y el formato efectivos."})
    projects = _commands(groups["project"], "action", {
        "create": "Crea o reabre un proyecto idéntico.", "list": "Lista los proyectos disponibles.",
        "show": "Consulta el manifiesto.", "export": "Exporta el proyecto a la raíz de intercambio.",
        "import": "Valida e importa un proyecto sin reemplazar otro.",
    })
    for name, cmd in projects.items():
        if name != "list":
            cmd.add_argument("project_id", help="ID del proyecto.")
    projects["create"].add_argument("--name", help="Nombre del proyecto. Por defecto usa el ID.")
    projects["create"].add_argument("--language", default="es", help="Idioma del proyecto (es).")
    _confirmation(projects["import"])
    _memories(groups["memory"])
    sources = _commands(groups["source"], "action", {
        "add": "Guarda Markdown autorizado en UTF-8.", "list": "Lista los ID de las fuentes.",
        "show": "Lee el documento como datos de texto.",
    })
    for name, cmd in sources.items():
        cmd.add_argument("project_id", help="ID del proyecto.")
        if name != "list":
            cmd.add_argument("--source-id", required=True, help="ID de la fuente.")
    sources["add"].add_argument("--file", required=True, help="Archivo .md local de lectura explícita.")
    indexes = _commands(groups["index"], "action", {
        "status": "Audita la proyección y los originales.",
        "refresh": "Actualiza una memoria concreta.",
        "recover": "Recupera el índice desactualizado o ausente.",
        "rebuild": "Reconstruye todo el índice desde los originales.",
    })
    indexes["refresh"].add_argument("project_id", help="ID del proyecto.")
    indexes["refresh"].add_argument("--memory-id", required=True, help="ID de memoria.")
    return parser


def parse(argv: Sequence[str]) -> argparse.Namespace:
    root = build_parser()
    args = root.parse_args(argv)
    if not argv:
        root.print_help()
        raise SystemExit(0)
    if getattr(args, "version", False):
        return args
    if not hasattr(args, "group"):
        root.error("Selecciona un comando. Usa contextdb --help.")
    if args.group not in ("init", "doctor") and not getattr(args, "action", None):
        root.error(f"Falta el subcomando de {args.group}. Usa {args.group} --help.")
    return args
