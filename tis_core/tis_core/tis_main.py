import argparse
from pathlib import Path
from typing import Optional, Sequence

from tis_core.commands.build_dependencies import run as build_dependencies
from tis_core.commands.init import run as initialize


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="tis")
    parser.add_argument("command", choices=("init", "build_dependencies"))
    args = parser.parse_args(argv)
    directory = Path.cwd()

    if args.command == "init":
        return initialize(directory)
    return build_dependencies(directory)


if __name__ == "__main__":
    raise SystemExit(main())
