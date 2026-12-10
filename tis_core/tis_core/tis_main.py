import argparse
from pathlib import Path
from typing import Optional, Sequence

from tis_core.commands.build_dependencies import run as build_dependencies
from tis_core.commands.diff import run as show_diff
from tis_core.commands.init import run as initialize


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="tis")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("init")
    build_parser = subparsers.add_parser("build_dependencies")
    build_parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="write the dependency graph as JSON to stdout",
    )
    subparsers.add_parser("diff")
    args = parser.parse_args(argv)
    directory = Path.cwd()

    if args.command == "init":
        return initialize(directory)
    if args.command == "build_dependencies":
        return build_dependencies(directory, json_output=args.json_output)
    return show_diff(directory)


if __name__ == "__main__":
    raise SystemExit(main())
