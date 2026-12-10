import argparse
import queue
import threading
import tkinter as tk
from collections import defaultdict
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Dict, List, Optional, Tuple

from .client import (
    GraphData,
    GraphEdge,
    GraphNode,
    TISCommandClient,
    TISCommandError,
    issue_lines,
)


class GraphVisualizer:
    def __init__(
        self,
        root: tk.Tk,
        project_root: Path,
        client: TISCommandClient,
    ) -> None:
        self.root = root
        self.project_root = project_root
        self.client = client
        self._results: queue.Queue[
            Tuple[Optional[GraphData], Optional[str]]
        ] = queue.Queue()
        self._refreshing = False

        root.title("TIS Dependency Graph")
        root.geometry("1000x700")
        root.minsize(700, 450)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)

        toolbar = ttk.Frame(root, padding=(10, 8))
        toolbar.grid(row=0, column=0, sticky="ew")
        ttk.Label(toolbar, text=f"Project: {project_root}").pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )
        self.refresh_button = ttk.Button(
            toolbar,
            text="Refresh from TIS",
            command=self.refresh,
        )
        self.refresh_button.pack(side=tk.RIGHT)

        graph_frame = ttk.Frame(root)
        graph_frame.grid(row=1, column=0, sticky="nsew")
        graph_frame.columnconfigure(0, weight=1)
        graph_frame.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(
            graph_frame,
            background="#ffffff",
            highlightthickness=0,
        )
        horizontal = ttk.Scrollbar(
            graph_frame,
            orient=tk.HORIZONTAL,
            command=self.canvas.xview,
        )
        vertical = ttk.Scrollbar(
            graph_frame,
            orient=tk.VERTICAL,
            command=self.canvas.yview,
        )
        self.canvas.configure(
            xscrollcommand=horizontal.set,
            yscrollcommand=vertical.set,
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")

        self.status = ttk.Label(root, padding=(10, 4), text="Loading graph...")
        self.status.grid(row=2, column=0, sticky="ew")
        self.issues = ttk.Label(
            root,
            padding=(10, 4),
            justify=tk.LEFT,
            anchor=tk.W,
            wraplength=950,
        )
        self.issues.grid(row=3, column=0, sticky="ew")
        self.refresh()

    def refresh(self) -> None:
        if self._refreshing:
            return
        self._refreshing = True
        self.refresh_button.configure(state=tk.DISABLED)
        self.status.configure(text="Building graph with TIS...")
        threading.Thread(target=self._refresh_worker, daemon=True).start()
        self.root.after(100, self._poll_results)

    def _refresh_worker(self) -> None:
        try:
            graph = self.client.build_graph(self.project_root)
        except TISCommandError as error:
            self._results.put((None, str(error)))
        else:
            self._results.put((graph, None))

    def _poll_results(self) -> None:
        try:
            graph, error = self._results.get_nowait()
        except queue.Empty:
            if self._refreshing:
                self.root.after(100, self._poll_results)
            return

        self._refreshing = False
        self.refresh_button.configure(state=tk.NORMAL)
        if error is not None:
            self.status.configure(text="Could not refresh the dependency graph.")
            messagebox.showerror("TIS graph error", error, parent=self.root)
            return
        if graph is not None:
            self._render_graph(graph)

    def _render_graph(self, graph: GraphData) -> None:
        self.canvas.delete("all")
        nodes = graph["nodes"]
        edges = graph["edges"]
        if not nodes:
            self.canvas.create_text(
                300,
                180,
                text="No registered specifications",
                fill="#555555",
                font=("Segoe UI", 14),
            )
            self.canvas.configure(scrollregion=(0, 0, 600, 360))
        else:
            positions = self._layout_nodes(graph)
            self._draw_edges(edges, positions)
            self._draw_nodes(nodes, positions, graph["cycles"])
            max_x = max(position[0] for position in positions.values())
            max_y = max(position[1] for position in positions.values())
            self.canvas.configure(
                scrollregion=(0, 0, max_x + 180, max_y + 100)
            )

        self.status.configure(
            text=(
                f"{len(nodes)} specifications | {len(edges)} dependencies | "
                f"{len(graph['unresolved_imports'])} unresolved | "
                f"{len(graph['ambiguous_imports'])} ambiguous | "
                f"{len(graph['cycles'])} cycles"
            )
        )
        details = issue_lines(graph)
        self.issues.configure(
            text="\n".join(details) if details else "No graph issues."
        )

    @staticmethod
    def _layout_nodes(graph: GraphData) -> Dict[str, Tuple[float, float]]:
        nodes = graph["nodes"]
        order = graph["topological_order"]
        positions: Dict[str, Tuple[float, float]] = {}

        if order is not None:
            dependencies: Dict[str, List[str]] = defaultdict(list)
            for edge in graph["edges"]:
                dependencies[edge["from"]].append(edge["to"])
            ranks: Dict[str, int] = {}
            for spec_id in order:
                ranks[spec_id] = max(
                    (ranks[dependency] + 1 for dependency in dependencies[spec_id]),
                    default=0,
                )
            levels: Dict[int, List[GraphNode]] = defaultdict(list)
            for node in nodes:
                levels[ranks[node["id"]]].append(node)
            for rank in sorted(levels):
                for index, node in enumerate(sorted(levels[rank], key=lambda item: item["id"])):
                    positions[node["id"]] = (
                        130 + rank * 300,
                        90 + index * 145,
                    )
        else:
            for index, node in enumerate(sorted(nodes, key=lambda item: item["id"])):
                positions[node["id"]] = (
                    130 + (index % 4) * 300,
                    90 + (index // 4) * 145,
                )
        return positions

    def _draw_edges(
        self,
        edges: List[GraphEdge],
        positions: Dict[str, Tuple[float, float]],
    ) -> None:
        for edge in edges:
            source = positions[edge["from"]]
            target = positions[edge["to"]]
            if source == target:
                self.canvas.create_line(
                    source[0] + 65,
                    source[1] - 25,
                    source[0] + 115,
                    source[1] - 45,
                    source[0] + 115,
                    source[1] + 30,
                    source[0] + 65,
                    source[1] + 25,
                    smooth=True,
                    arrow=tk.LAST,
                    width=2,
                    fill="#64748b",
                )
                continue

            dx = target[0] - source[0]
            dy = target[1] - source[1]
            scale = min(
                90 / abs(dx) if dx else float("inf"),
                40 / abs(dy) if dy else float("inf"),
            )
            start = (source[0] + dx * scale, source[1] + dy * scale)
            end = (target[0] - dx * scale, target[1] - dy * scale)
            self.canvas.create_line(
                *start,
                *end,
                arrow=tk.LAST,
                width=2,
                fill="#64748b",
            )

    def _draw_nodes(
        self,
        nodes: List[GraphNode],
        positions: Dict[str, Tuple[float, float]],
        cycles: List[List[str]],
    ) -> None:
        cyclic_ids = {spec_id for cycle in cycles for spec_id in cycle}
        for node in nodes:
            x, y = positions[node["id"]]
            fill = "#fee2e2" if node["id"] in cyclic_ids else "#e8f0fe"
            self.canvas.create_rectangle(
                x - 90,
                y - 40,
                x + 90,
                y + 40,
                fill=fill,
                outline="#334155",
                width=2,
            )
            self.canvas.create_text(
                x,
                y,
                text=f"{node['name']}\n{node['id']}\n{node['file']}",
                width=168,
                justify=tk.CENTER,
                font=("Segoe UI", 9),
            )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="External Tkinter UI for the TIS dependency graph."
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=Path.cwd(),
        help="TIS project directory (defaults to the current directory)",
    )
    parser.add_argument(
        "--tis-command",
        default="tis",
        help="TIS executable to invoke (defaults to 'tis')",
    )
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args(argv)

    root = tk.Tk()
    GraphVisualizer(
        root,
        args.project.resolve(),
        TISCommandClient(executable=args.tis_command, timeout=args.timeout),
    )
    root.mainloop()
    return 0
