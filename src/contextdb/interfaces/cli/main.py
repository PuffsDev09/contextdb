import argparse
from importlib.metadata import version


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="contextdb",
        description="ContextDB administra la memoria de proyectos.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {version('contextdb')}",
        help="Muestra la versión instalada y termina.",
    )
    parser.parse_args()
    parser.print_help()
    return 0
