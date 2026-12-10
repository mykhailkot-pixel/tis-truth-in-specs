import json
import sys
from pathlib import Path

from tis_core.commands.diff import print_section_changes
from tis_core.services.hashed_levels import (
    build_section_snapshots,
    compare_sections,
    load_hashed_levels,
    resolve_unit_ids,
    save_hashed_levels,
)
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
    hashed_levels_path = tis_dir / "hashed_levels.json"
    has_previous_snapshot = hashed_levels_path.exists()
    try:
        existing = load_existing_registry(registry_path)
        registry = build_registry(specs_dir, existing)
        previous_sections = load_hashed_levels(hashed_levels_path)
        current_sections = resolve_unit_ids(
            previous_sections,
            build_section_snapshots(specs_dir),
        )
        changes = compare_sections(previous_sections, current_sections)
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    if has_previous_snapshot:
        print_section_changes(changes)

    save_hashed_levels(hashed_levels_path, current_sections)
    registry_path.write_text(
        json.dumps(registry, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Generated {registry_path}")
    print(f"Updated {hashed_levels_path}")
    return 0
