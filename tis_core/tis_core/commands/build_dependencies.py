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
from tis_core.services.dependencies import DependencyGraph, build_dependency_graph
from tis_core.services.registry import build_registry, load_existing_registry


def _report_graph_issues(graph: DependencyGraph) -> None:
    for issue in graph.unresolved_imports:
        print(
            f"Unresolved import in {issue.source_file}:{issue.line}: "
            f"{issue.imported!r}",
            file=sys.stderr,
        )
    for issue in graph.ambiguous_imports:
        candidates = ", ".join(issue.candidates)
        print(
            f"Ambiguous import in {issue.source_file}:{issue.line}: "
            f"{issue.imported!r} matches {candidates}",
            file=sys.stderr,
        )
    for issue in graph.self_dependencies:
        print(
            f"Self-dependency in {issue.source_file}:{issue.line}: "
            f"{issue.source_id}",
            file=sys.stderr,
        )
    for cycle in graph.find_cycles():
        print(
            "Dependency cycle involves: " + ", ".join(cycle),
            file=sys.stderr,
        )


def run(directory: Path, *, json_output: bool = False) -> int:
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
    dependency_graph_path = tis_dir / "dependency_graph.json"
    has_previous_snapshot = hashed_levels_path.exists()
    try:
        existing = load_existing_registry(registry_path)
        registry = build_registry(specs_dir, existing)
        dependency_graph = build_dependency_graph(specs_dir, registry)
        previous_sections = load_hashed_levels(hashed_levels_path)
        current_sections = resolve_unit_ids(
            previous_sections,
            build_section_snapshots(specs_dir),
        )
        changes = compare_sections(previous_sections, current_sections)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    if has_previous_snapshot and not json_output:
        print_section_changes(changes)

    save_hashed_levels(hashed_levels_path, current_sections)
    registry_path.write_text(
        json.dumps(registry, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    graph_data = dependency_graph.to_dict()
    dependency_graph_path.write_text(
        json.dumps(graph_data, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    _report_graph_issues(dependency_graph)
    if json_output:
        print(
            json.dumps(graph_data, ensure_ascii=False, sort_keys=True)
        )
        return 0

    print(f"Generated {registry_path}")
    print(f"Updated {hashed_levels_path}")
    print(f"Updated {dependency_graph_path}")
    return 0
