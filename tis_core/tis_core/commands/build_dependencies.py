import difflib
import json
import sys
from pathlib import Path
from typing import List

from tis_core.services.hashed_levels import (
    SectionChange,
    SectionSnapshot,
    build_section_snapshots,
    compare_sections,
    load_hashed_levels,
    resolve_section_ids,
    save_hashed_levels,
)
from tis_core.services.registry import build_registry, load_existing_registry


def _print_section_changes(changes: List[SectionChange]) -> None:
    if not changes:
        print("No spec section changes detected.")
        return

    for change in changes:
        snapshot = change.current or change.previous
        if snapshot is None:
            continue

        print(
            f"{change.status.title()}: {snapshot.file} "
            f"(# {snapshot.level_one} > ## {snapshot.level_two})"
        )
        previous_content = change.previous.content if change.previous else ""
        current_content = change.current.content if change.current else ""
        diff = difflib.unified_diff(
            _diff_lines(previous_content),
            _diff_lines(current_content),
            fromfile=f"previous/{snapshot.file}" if change.previous else "/dev/null",
            tofile=f"current/{snapshot.file}" if change.current else "/dev/null",
        )
        for line in diff:
            print(line, end="" if line.endswith("\n") else "\n")


def _diff_lines(content: str) -> List[str]:
    return [f"{line}\n" for line in content.splitlines()]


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
    try:
        existing = load_existing_registry(registry_path)
        registry = build_registry(specs_dir, existing)
        previous_sections = load_hashed_levels(hashed_levels_path)
        current_sections = resolve_section_ids(
            previous_sections,
            build_section_snapshots(specs_dir),
        )
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    changes = compare_sections(previous_sections, current_sections)
    registry_path.write_text(
        json.dumps(registry, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    save_hashed_levels(hashed_levels_path, current_sections)
    print(f"Generated {registry_path}")
    print(f"Updated {hashed_levels_path}")
    _print_section_changes(changes)
    return 0
