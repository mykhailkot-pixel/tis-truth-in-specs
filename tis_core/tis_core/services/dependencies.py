from __future__ import annotations

from dataclasses import dataclass
from heapq import heappop, heappush
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Set, Tuple

from tis_core.parser.parser import read_spec_imports


@dataclass(frozen=True)
class ImportIssue:
    source_id: str
    source_file: str
    imported: str
    line: int
    candidates: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, object]:
        result: Dict[str, object] = {
            "source_id": self.source_id,
            "source_file": self.source_file,
            "import": self.imported,
            "line": self.line,
        }
        if self.candidates:
            result["candidates"] = list(self.candidates)
        return result


class DependencyCycleError(ValueError):
    def __init__(self, cycles: List[List[str]]) -> None:
        self.cycles = cycles
        details = "; ".join(", ".join(cycle) for cycle in cycles)
        super().__init__(f"Dependency graph contains cycles: {details}")


@dataclass(frozen=True)
class DependencyGraph:
    nodes: Mapping[str, Mapping[str, str]]
    edges: Set[Tuple[str, str]]
    unresolved_imports: Tuple[ImportIssue, ...]
    ambiguous_imports: Tuple[ImportIssue, ...]
    self_dependencies: Tuple[ImportIssue, ...]

    def direct_dependencies(self, spec_id: str) -> List[str]:
        self._require_node(spec_id)
        return sorted(
            target for source, target in self.edges if source == spec_id
        )

    def dependents(self, spec_id: str) -> List[str]:
        self._require_node(spec_id)
        return sorted(
            source for source, target in self.edges if target == spec_id
        )

    def transitive_dependencies(self, spec_id: str) -> List[str]:
        self._require_node(spec_id)
        visited: Set[str] = set()
        pending = self.direct_dependencies(spec_id)
        while pending:
            dependency = pending.pop()
            if dependency in visited:
                continue
            visited.add(dependency)
            pending.extend(self.direct_dependencies(dependency))
        visited.discard(spec_id)
        return sorted(visited)

    def find_cycles(self) -> List[List[str]]:
        adjacency = {spec_id: set() for spec_id in self.nodes}
        for source, target in self.edges:
            adjacency[source].add(target)

        indices: Dict[str, int] = {}
        low_links: Dict[str, int] = {}
        stack: List[str] = []
        on_stack: Set[str] = set()
        cycles: List[List[str]] = []
        next_index = 0

        def visit(spec_id: str) -> None:
            nonlocal next_index
            indices[spec_id] = next_index
            low_links[spec_id] = next_index
            next_index += 1
            stack.append(spec_id)
            on_stack.add(spec_id)

            for dependency in sorted(adjacency[spec_id]):
                if dependency not in indices:
                    visit(dependency)
                    low_links[spec_id] = min(
                        low_links[spec_id], low_links[dependency]
                    )
                elif dependency in on_stack:
                    low_links[spec_id] = min(
                        low_links[spec_id], indices[dependency]
                    )

            if low_links[spec_id] != indices[spec_id]:
                return

            component: List[str] = []
            while True:
                member = stack.pop()
                on_stack.remove(member)
                component.append(member)
                if member == spec_id:
                    break
            if len(component) > 1 or spec_id in adjacency[spec_id]:
                cycles.append(sorted(component))

        for spec_id in sorted(self.nodes):
            if spec_id not in indices:
                visit(spec_id)
        return sorted(cycles)

    def topological_order(self) -> List[str]:
        cycles = self.find_cycles()
        if cycles:
            raise DependencyCycleError(cycles)

        remaining_dependencies = {
            spec_id: set() for spec_id in self.nodes
        }
        dependents = {spec_id: set() for spec_id in self.nodes}
        for source, target in self.edges:
            remaining_dependencies[source].add(target)
            dependents[target].add(source)

        ready: List[str] = []
        for spec_id, dependencies in remaining_dependencies.items():
            if not dependencies:
                heappush(ready, spec_id)

        order: List[str] = []
        while ready:
            spec_id = heappop(ready)
            order.append(spec_id)
            for dependent in sorted(dependents[spec_id]):
                remaining_dependencies[dependent].remove(spec_id)
                if not remaining_dependencies[dependent]:
                    heappush(ready, dependent)
        return order

    def to_dict(self) -> Dict[str, object]:
        cycles = self.find_cycles()
        return {
            "nodes": [
                {
                    "id": spec_id,
                    "file": self.nodes[spec_id]["file"],
                    "name": self.nodes[spec_id]["name"],
                }
                for spec_id in sorted(self.nodes)
            ],
            "edges": [
                {"from": source, "to": target}
                for source, target in sorted(self.edges)
            ],
            "unresolved_imports": [
                issue.to_dict() for issue in self.unresolved_imports
            ],
            "ambiguous_imports": [
                issue.to_dict() for issue in self.ambiguous_imports
            ],
            "self_dependencies": [
                issue.to_dict() for issue in self.self_dependencies
            ],
            "cycles": cycles,
            "topological_order": None if cycles else self.topological_order(),
        }

    def _require_node(self, spec_id: str) -> None:
        if spec_id not in self.nodes:
            raise KeyError(f"Unknown specification ID: {spec_id}")


def build_dependency_graph(
    specs_dir: Path,
    registry: Mapping[str, Mapping[str, str]],
) -> DependencyGraph:
    nodes: Dict[str, Dict[str, str]] = {}
    ids_by_file: Dict[str, List[str]] = {}

    for spec_id in sorted(registry):
        if not isinstance(spec_id, str):
            raise ValueError("Registry contains a non-string specification ID.")
        spec = registry[spec_id]
        if not isinstance(spec, Mapping):
            raise ValueError(f"Invalid registry entry for {spec_id!r}.")
        file_name = spec.get("file")
        name = spec.get("name")
        if not isinstance(file_name, str) or not isinstance(name, str):
            raise ValueError(f"Invalid registry entry for {spec_id!r}.")
        normalized_file = _normalize_path(file_name)
        if normalized_file is None:
            raise ValueError(
                f"Invalid registry file path for {spec_id!r}: {file_name!r}"
            )
        spec_path = _path_under_specs(specs_dir, normalized_file)
        if not spec_path.is_file():
            raise ValueError(
                f"Registry file for {spec_id!r} does not exist: {spec_path}"
            )
        nodes[spec_id] = {"file": normalized_file, "name": name}
        ids_by_file.setdefault(normalized_file, []).append(spec_id)

    for spec_ids in ids_by_file.values():
        spec_ids.sort()

    edges: Set[Tuple[str, str]] = set()
    unresolved: List[ImportIssue] = []
    ambiguous: List[ImportIssue] = []
    self_dependencies: List[ImportIssue] = []

    for source_id in sorted(nodes):
        source_file = nodes[source_id]["file"]
        source_path = _path_under_specs(specs_dir, source_file)
        for spec_import in read_spec_imports(source_path):
            imported_file = _normalize_path(spec_import.path)
            matches = ids_by_file.get(imported_file, []) if imported_file else []
            issue = ImportIssue(
                source_id=source_id,
                source_file=source_file,
                imported=spec_import.path,
                line=spec_import.line,
                candidates=tuple(matches),
            )
            if not matches:
                unresolved.append(issue)
            elif len(matches) > 1:
                ambiguous.append(issue)
            else:
                target_id = matches[0]
                edges.add((source_id, target_id))
                if source_id == target_id:
                    self_dependencies.append(issue)

    issue_order = lambda item: (
        item.source_id,
        item.line,
        item.imported,
        item.candidates,
    )
    return DependencyGraph(
        nodes=nodes,
        edges=edges,
        unresolved_imports=tuple(sorted(unresolved, key=issue_order)),
        ambiguous_imports=tuple(sorted(ambiguous, key=issue_order)),
        self_dependencies=tuple(sorted(self_dependencies, key=issue_order)),
    )


def _normalize_path(path: str) -> Optional[str]:
    value = path.strip().replace("\\", "/")
    if (
        not value
        or value.startswith("/")
        or (len(value) > 1 and value[1] == ":")
    ):
        return None

    parts: List[str] = []
    for part in value.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            return None
        parts.append(part)
    return "/".join(parts) if parts else None


def _path_under_specs(specs_dir: Path, relative_path: str) -> Path:
    return specs_dir.joinpath(*relative_path.split("/"))
