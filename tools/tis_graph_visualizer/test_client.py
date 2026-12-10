import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import cast
from unittest.mock import patch

from tools.tis_graph_visualizer.client import (
    GraphData,
    TISCommandClient,
    TISCommandError,
)
from tools.tis_graph_visualizer.visualizer import GraphVisualizer


class TISCommandClientTests(unittest.TestCase):
    @staticmethod
    def _graph():
        return {
            "nodes": [
                {"id": "spec_0001", "file": "a.tis.md", "name": "A"},
                {"id": "spec_0002", "file": "b.tis.md", "name": "B"},
            ],
            "edges": [{"from": "spec_0001", "to": "spec_0002"}],
            "unresolved_imports": [],
            "ambiguous_imports": [],
            "self_dependencies": [],
            "cycles": [],
            "topological_order": ["spec_0002", "spec_0001"],
        }

    @patch("tools.tis_graph_visualizer.client.subprocess.run")
    def test_calls_tis_json_command_and_parses_graph(self, run_process) -> None:
        run_process.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps(self._graph()),
            stderr="",
        )
        client = TISCommandClient(executable="tis-dev", timeout=45)

        with tempfile.TemporaryDirectory() as temporary_directory:
            project = Path(temporary_directory)
            graph = client.build_graph(project)

        self.assertEqual(graph["edges"][0]["to"], "spec_0002")
        command = run_process.call_args.args[0]
        self.assertEqual(command, ["tis-dev", "build_dependencies", "--json"])
        self.assertEqual(run_process.call_args.kwargs["cwd"], project)
        self.assertEqual(run_process.call_args.kwargs["timeout"], 45)

    @patch("tools.tis_graph_visualizer.client.subprocess.run")
    def test_nonzero_tis_command_reports_stderr(self, run_process) -> None:
        run_process.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=1,
            stdout="",
            stderr="The .tis folder does not exist.",
        )

        with self.assertRaisesRegex(TISCommandError, "The .tis folder"):
            TISCommandClient().build_graph(Path.cwd())

    @patch("tools.tis_graph_visualizer.client.subprocess.run")
    def test_invalid_json_is_rejected(self, run_process) -> None:
        run_process.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="not-json",
            stderr="",
        )

        with self.assertRaisesRegex(TISCommandError, "invalid graph JSON"):
            TISCommandClient().build_graph(Path.cwd())

    @patch("tools.tis_graph_visualizer.client.subprocess.run")
    def test_cyclic_graph_must_not_include_topological_order(
        self, run_process
    ) -> None:
        graph = self._graph()
        graph["cycles"] = [["spec_0001", "spec_0002"]]
        run_process.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps(graph),
            stderr="",
        )

        with self.assertRaisesRegex(TISCommandError, "when cyclic"):
            TISCommandClient().build_graph(Path.cwd())

    def test_layout_places_dependencies_before_dependents(self) -> None:
        positions = GraphVisualizer._layout_nodes(cast(GraphData, self._graph()))

        self.assertLess(positions["spec_0002"][0], positions["spec_0001"][0])


if __name__ == "__main__":
    unittest.main()
