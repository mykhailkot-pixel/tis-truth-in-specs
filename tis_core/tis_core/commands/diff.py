import sys
from pathlib import Path
from typing import Dict, List

from tis_core.services.hashed_levels import (
    SectionChange,
    build_section_snapshots,
    compare_sections,
    load_hashed_levels,
    resolve_unit_ids,
)


def print_section_changes(changes: List[SectionChange]) -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    encoding = (getattr(sys.stdout, "encoding", "") or "").lower()
    if reconfigure is not None and encoding != "utf-8":
        reconfigure(encoding="utf-8")

    grouped: Dict[str, Dict[str, List[str]]] = {}
    for change in changes:
        if change.status in ("modified", "context_changed"):
            if change.previous is None or change.current is None:
                raise ValueError(
                    "Modified section must have previous and current snapshots"
                )
            heading = change.current.level_two
            if change.previous.level_two != change.current.level_two:
                heading = f"{change.previous.level_two} → {change.current.level_two}"
            if change.status == "modified" and change.context_changed:
                heading += " (content and context changed)"
            file_name = change.current.file
        elif change.status == "unchanged":
            continue
        elif change.status == "added":
            if change.current is None:
                raise ValueError("Added section must have a current snapshot")
            heading = change.current.level_two
            file_name = change.current.file
        elif change.status == "deleted":
            if change.previous is None:
                raise ValueError("Deleted section must have a previous snapshot")
            heading = change.previous.level_two
            file_name = change.previous.file
        else:
            raise ValueError(f"Unknown section change status: {change.status}")

        file_changes = grouped.setdefault(file_name, {})
        file_changes.setdefault(change.status, []).append(heading)

    labels = {
        "modified": "Modified",
        "context_changed": "Context changed",
        "added": "Added",
        "deleted": "Deleted",
    }
    for file_index, file_name in enumerate(sorted(grouped)):
        if file_index:
            print()
        print(file_name)
        for status in ("modified", "context_changed", "added", "deleted"):
            headings = grouped[file_name].get(status, [])
            if headings:
                print(f"\n{labels[status]}:")
                for heading in headings:
                    print(f"- {heading}")


def run(directory: Path) -> int:
    tis_dir = directory / ".tis"
    if not tis_dir.is_dir():
        print("The .tis folder does not exist. Run `tis init` first.", file=sys.stderr)
        return 1

    specs_dir = directory / "specs"
    if not specs_dir.is_dir():
        print(f"The specs folder does not exist: {specs_dir}", file=sys.stderr)
        return 1

    hashed_levels_path = tis_dir / "hashed_levels.json"
    if not hashed_levels_path.is_file():
        print(
            "No previous specification snapshot. Run `tis build_dependencies` first.",
            file=sys.stderr,
        )
        return 1

    try:
        previous_sections = load_hashed_levels(hashed_levels_path)
        current_sections = resolve_unit_ids(
            previous_sections,
            build_section_snapshots(specs_dir),
        )
        changes = compare_sections(previous_sections, current_sections)
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    print_section_changes(changes)
    return 0
