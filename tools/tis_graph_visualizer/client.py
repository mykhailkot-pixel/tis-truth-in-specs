import json
import math
import subprocess
from os import PathLike
from pathlib import Path
from typing import Dict, List, Optional, TypedDict, Union, cast


class GraphNode(TypedDict):
    id: str
    file: str
    name: str


GraphEdge = TypedDict("GraphEdge", {"from": str, "to": str})


class GraphData(TypedDict):
    nodes: List[GraphNode]
    edges: List[GraphEdge]
    unresolved_imports: List[Dict[str, object]]
    ambiguous_imports: List[Dict[str, object]]
    self_dependencies: List[Dict[str, object]]
    cycles: List[List[str]]
    topological_order: Optional[List[str]]


class TISCommandError(RuntimeError):
    """Raised when the TIS JSON command cannot provide a graph."""


class TISCommandClient:
    def __init__(
        self,
        executable: Union[str, PathLike[str]] = "tis",
        timeout: float = 120.0,
    ) -> None:
        if not str(executable):
            raise ValueError("TIS executable must not be empty.")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("TIS timeout must be a positive finite number.")
        self.executable = str(executable)
        self.timeout = timeout

    def build_graph(self, project_root: Path) -> GraphData:
        command = [self.executable, "build_dependencies", "--json"]
        try:
            result = subprocess.run(
                command,
                cwd=project_root,
                capture_output=True,
                check=False,
                encoding="utf-8",
                errors="replace",
                text=True,
                timeout=self.timeout,
            )
        except FileNotFoundError as error:
            raise TISCommandError(
                f"TIS command was not found: {self.executable}"
            ) from error
        except subprocess.TimeoutExpired as error:
            raise TISCommandError(
                f"TIS graph command exceeded the {self.timeout:g}-second timeout."
            ) from error
        except OSError as error:
            raise TISCommandError(f"Could not run TIS: {error}") from error

        if result.returncode != 0:
            details = (result.stderr or "").strip() or (result.stdout or "").strip()
            message = f"TIS graph command exited with status {result.returncode}."
            if details:
                message += f" {details}"
            raise TISCommandError(message)

        try:
            graph = json.loads(result.stdout or "")
        except json.JSONDecodeError as error:
            raise TISCommandError(
                f"TIS returned invalid graph JSON: {error.msg}."
            ) from error
        except TypeError as error:
            raise TISCommandError("TIS returned invalid graph JSON.") from error
        return _validate_graph(graph)


def _validate_graph(value: object) -> GraphData:
    if not isinstance(value, dict):
        raise TISCommandError("TIS graph response must be a JSON object.")

    required_fields = {
        "nodes",
        "edges",
        "unresolved_imports",
        "ambiguous_imports",
        "self_dependencies",
        "cycles",
        "topological_order",
    }
    if not required_fields.issubset(value):
        missing = ", ".join(sorted(required_fields - set(value)))
        raise TISCommandError(f"TIS graph response is missing fields: {missing}.")

    nodes = value["nodes"]
    if not isinstance(nodes, list):
        raise TISCommandError("TIS graph nodes must be a list.")
    node_ids: List[str] = []
    for node in nodes:
        if (
            not isinstance(node, dict)
            or not isinstance(node.get("id"), str)
            or not isinstance(node.get("file"), str)
            or not isinstance(node.get("name"), str)
        ):
            raise TISCommandError("TIS graph contains an invalid node.")
        node_ids.append(node["id"])
    if len(node_ids) != len(set(node_ids)):
        raise TISCommandError("TIS graph contains duplicate node IDs.")

    edges = value["edges"]
    if not isinstance(edges, list):
        raise TISCommandError("TIS graph edges must be a list.")
    known_ids = set(node_ids)
    for edge in edges:
        if not isinstance(edge, dict):
            raise TISCommandError("TIS graph contains an invalid edge.")
        source = edge.get("from")
        target = edge.get("to")
        if (
            not isinstance(source, str)
            or source not in known_ids
            or not isinstance(target, str)
            or target not in known_ids
        ):
            raise TISCommandError("TIS graph contains an invalid edge.")

    for field in (
        "unresolved_imports",
        "ambiguous_imports",
        "self_dependencies",
    ):
        if not isinstance(value[field], list):
            raise TISCommandError(f"TIS graph field {field!r} must be a list.")
        if not all(isinstance(issue, dict) for issue in value[field]):
            raise TISCommandError(f"TIS graph field {field!r} contains invalid data.")

    cycles = value["cycles"]
    if not isinstance(cycles, list) or not all(
        isinstance(cycle, list)
        and all(isinstance(spec_id, str) and spec_id in known_ids for spec_id in cycle)
        for cycle in cycles
    ):
        raise TISCommandError("TIS graph cycles contain invalid data.")

    topological_order = value["topological_order"]
    if topological_order is not None and (
        not isinstance(topological_order, list)
        or len(topological_order) != len(known_ids)
        or not all(isinstance(spec_id, str) for spec_id in topological_order)
        or set(topological_order) != known_ids
    ):
        raise TISCommandError("TIS graph has an invalid topological order.")
    if cycles and topological_order is not None:
        raise TISCommandError(
            "TIS graph must not provide a topological order when cyclic."
        )

    return cast(GraphData, value)


def issue_lines(graph: GraphData) -> List[str]:
    lines: List[str] = []
    issue_labels = (
        ("unresolved_imports", "Unresolved"),
        ("ambiguous_imports", "Ambiguous"),
        ("self_dependencies", "Self-dependency"),
    )
    for field, label in issue_labels:
        for issue in graph[field]:
            lines.append(
                f"{label}: {issue.get('source_file', '?')}:"
                f"{issue.get('line', '?')} imports {issue.get('import', '?')}"
            )

    for cycle in graph["cycles"]:
        lines.append("Cycle: " + ", ".join(cycle))
    return lines
