import json
import sys
from pathlib import Path

from tis_core.services.registry import build_registry, load_existing_registry


def run(directory: Path) -> int:
    tis_dir = directory / ".tis"
    if not tis_dir.is_dir():
        print("The .tis folder does not exist. Run `tis init` first.", file=sys.stderr)
        return 1

    specs_dir = directory / "specs"
    if not specs_dir.is_dir():
        print(f"The specs folder does not exist: {specs_dir}", file=sys.stderr)
        return 1

    registry_path = tis_dir / "registry.json"
    try:
        existing = load_existing_registry(registry_path)
        registry = build_registry(specs_dir, existing)
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    registry_path.write_text(
        json.dumps(registry, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Generated {registry_path}")
    return 0
