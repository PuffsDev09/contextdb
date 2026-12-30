"""Configuración local v1. Las rutas TOML son absolutas y la lista de claves es cerrada."""

import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from contextdb.adapters.storage.local import checked_path, write_once
from contextdb.ports.storage import UnsafePathError


class ConfigError(Exception):
    """Configuración ausente, insegura o incompatible."""


@dataclass(frozen=True, slots=True)
class Settings:
    home: Path
    memory_root: Path
    sqlite_path: Path
    exchange_root: Path
    output: str

    @property
    def file(self) -> Path:
        return self.home / "config.toml"

    def values(self) -> dict[str, str]:
        return {
            "memory_root": str(self.memory_root), "sqlite_path": str(self.sqlite_path),
            "exchange_root": str(self.exchange_root), "output": self.output,
        }


def _path(value: str, *, stored: bool = False) -> Path:
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise ConfigError("Ruta local vacía o inválida.")
    path = Path(value)
    if stored and not path.is_absolute():
        raise ConfigError("Las rutas guardadas deben ser absolutas.")
    if ".." in path.parts or (path.anchor and not path.is_absolute()):
        raise ConfigError("Indica una ruta completa o relativa sin '..'.")
    if os.name == "nt":
        if path.drive.startswith("\\\\"):
            raise ConfigError("Se requiere una unidad local.")
        for part in path.parts[1:] if path.anchor else path.parts:
            reserved = os.path.isreserved(part) if hasattr(os.path, "isreserved") else Path(part).is_reserved()
            if reserved or part.endswith((" ", ".")) or set(part) & set('<>:"|?*'):
                raise ConfigError("Ruta local incompatible con Windows.")
    full = path.absolute()
    try:
        return checked_path(full.parent, full)
    except (UnsafePathError, OSError) as error:
        raise ConfigError(f"Ruta local insegura o inaccesible: {full}.") from error


def _validate(settings: Settings) -> None:
    if settings.output not in ("text", "json"):
        raise ConfigError("output debe ser text o json.")
    if settings.sqlite_path.suffix.lower() not in {".sqlite", ".sqlite3", ".db"}:
        raise ConfigError("SQLite requiere extensión .db, .sqlite o .sqlite3.")
    if settings.sqlite_path.is_dir():
        raise ConfigError("La ruta de SQLite apunta a una carpeta.")
    for directory in (settings.home, settings.memory_root, settings.exchange_root, settings.sqlite_path.parent):
        if directory.exists() and not directory.is_dir():
            raise ConfigError(f"Se requiere un directorio: {directory}.")
        # También protege una instalación editable ejecutada desde otra carpeta.
        for parent in (directory, *directory.parents):
            if (parent / "src/contextdb").is_dir() and (parent / "pyproject.toml").is_file():
                raise ConfigError("Elige directorios fuera del repositorio del código de ContextDB.")
    for root in (settings.memory_root, settings.exchange_root):
        if root == Path(root.anchor) or settings.home.is_relative_to(root):
            raise ConfigError("La configuración debe quedar fuera de los originales y del intercambio.")
        if settings.sqlite_path.is_relative_to(root):
            raise ConfigError("Mantén SQLite fuera de las memorias y del intercambio.")
    if (settings.memory_root.is_relative_to(settings.exchange_root)
            or settings.exchange_root.is_relative_to(settings.memory_root)):
        raise ConfigError("Separa las raíces de almacenamiento e intercambio.")


def load_settings(
    options: Mapping[str, str], env: Mapping[str, str] = os.environ
) -> Settings:
    if "home" in options or "CONTEXTDB_HOME" in env:
        home = _path(options.get("home", env.get("CONTEXTDB_HOME", "")))
    elif os.name == "nt":
        home = _path(str(Path(env.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "ContextDB"))
    else:
        home = _path(str(Path(env.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "contextdb"))
    location = home / "config.toml"
    defaults = {
        "memory_root": str(home / "memory"), "sqlite_path": str(home / "local/index.sqlite3"),
        "exchange_root": str(home / "exchange"), "output": "text",
    }
    data = {}
    try:
        checked_path(home, location)
        if location.exists():
            with location.open("rb") as stream:
                data = tomllib.load(stream)
            if set(data) != defaults.keys() | {"schema_version"}:
                raise ConfigError("Campos desconocidos o ausentes en config.toml.")
            schema = data.pop("schema_version")
            if type(schema) is not int or schema != 1:
                raise ConfigError("Versión desconocida en config.toml. Se requiere v1.")
            for key, value in data.items():
                if key != "output":
                    _path(value, stored=True)
            _validate(Settings(home, Path(data["memory_root"]), Path(data["sqlite_path"]),
                               Path(data["exchange_root"]), data["output"]))
    except (OSError, UnsafePathError, ValueError, RecursionError) as error:
        raise ConfigError("No se puede leer config.toml. Verifica TOML, permisos y UTF-8.") from error

    def select(key: str) -> str:
        variable = "CONTEXTDB_" + key.upper()
        return options.get(key, env.get(variable, data.get(key, defaults[key])))

    settings = Settings(
        home, _path(select("memory_root")), _path(select("sqlite_path")),
        _path(select("exchange_root")), select("output"),
    )
    _validate(settings)
    return settings


def initialize(settings: Settings) -> bool:
    """Crea una sola vez la configuración efectiva. Las sobrescrituras posteriores son efímeras."""
    try:
        for directory in (
            settings.home, settings.memory_root / "projects", settings.sqlite_path.parent,
            settings.exchange_root / "projects",
        ):
            checked_path(directory, directory).mkdir(mode=0o700, parents=True, exist_ok=True)
        if settings.file.exists():
            return False
        lines = ["schema_version = 1"]
        for key, value in settings.values().items():
            lines.append(f"{key} = {json.dumps(value, ensure_ascii=False)}")
        write_once(settings.home, settings.file, ("\n".join(lines) + "\n").encode("utf-8"))
        return True
    except (OSError, UnsafePathError) as error:
        raise ConfigError("No se pudo preparar o publicar la configuración local.") from error
