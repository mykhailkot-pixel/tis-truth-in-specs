import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tis_core.commands.build_dependencies import run as build_dependencies
from tis_core.services.dependencies import (
    DependencyCycleError,
    build_dependency_graph,
)
from tis_core.tis_main import main as tis_main


class DependencyGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.specs_dir = Path(self.temporary_directory.name) / "specs"
        self.specs_dir.mkdir()

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def _write_specs(self, files):
        for relative_path, content in files.items():
            spec_path = self.specs_dir / Path(relative_path)
            spec_path.parent.mkdir(parents=True, exist_ok=True)
            spec_path.write_text(content, encoding="utf-8")

    @staticmethod
    def _registry(*entries):
        return {
            spec_id: {"file": file_name, "name": name}
            for spec_id, file_name, name in entries
        }

    def test_resolves_multiple_explicit_imports(self) -> None:
        registry = self._registry(
            ("spec_0001", "project.tis.md", "Project"),
            ("spec_0002", "domain/task.tis.md", "Task"),
            ("spec_0003", "storage/store.tis.md", "Store"),
        )
        self._write_specs(
            {
                "project.tis.md": (
                    "---\n"
                    "import domain/task.tis.md\n"
                    "import storage/store.tis.md\n"
                    "---\n"
                    "# Project\n"
                ),
                "domain/task.tis.md": "# Task\n",
                "storage/store.tis.md": "# Store\n",
            }
        )

        graph = build_dependency_graph(self.specs_dir, registry)

        self.assertEqual(
            graph.direct_dependencies("spec_0001"),
            ["spec_0002", "spec_0003"],
        )
        self.assertEqual(
            graph.edges,
            {("spec_0001", "spec_0002"), ("spec_0001", "spec_0003")},
        )
        self.assertEqual(graph.unresolved_imports, ())
        self.assertEqual(graph.ambiguous_imports, ())

    def test_unresolved_import_is_reported_without_an_edge(self) -> None:
        registry = self._registry(("spec_0001", "source.tis.md", "Source"))
        self._write_specs(
            {
                "source.tis.md": (
                    "---\nimport missing/target.tis.md\n---\n# Source\n"
                )
            }
        )

        graph = build_dependency_graph(self.specs_dir, registry)

        self.assertEqual(graph.edges, set())
        self.assertEqual(len(graph.unresolved_imports), 1)
        self.assertEqual(graph.unresolved_imports[0].imported, "missing/target.tis.md")

    def test_ambiguous_registry_file_matches_are_reported(self) -> None:
        registry = self._registry(
            ("spec_0001", "source.tis.md", "Source"),
            ("spec_0002", "target.tis.md", "Target One"),
            ("spec_0003", "target.tis.md", "Target Two"),
        )
        self._write_specs(
            {
                "source.tis.md": (
                    "---\nimport target.tis.md\n---\n# Source\n"
                ),
                "target.tis.md": "# Target\n",
            }
        )

        graph = build_dependency_graph(self.specs_dir, registry)

        self.assertEqual(graph.edges, set())
        self.assertEqual(len(graph.ambiguous_imports), 1)
        self.assertEqual(
            graph.ambiguous_imports[0].candidates,
            ("spec_0002", "spec_0003"),
        )

    def test_self_dependency_is_reported_and_detected_as_cycle(self) -> None:
        registry = self._registry(("spec_0001", "self.tis.md", "Self"))
        self._write_specs(
            {"self.tis.md": "---\nimport self.tis.md\n---\n# Self\n"}
        )

        graph = build_dependency_graph(self.specs_dir, registry)

        self.assertEqual(graph.edges, {("spec_0001", "spec_0001")})
        self.assertEqual(len(graph.self_dependencies), 1)
        self.assertEqual(graph.find_cycles(), [["spec_0001"]])
        with self.assertRaises(DependencyCycleError):
            graph.topological_order()

    def test_duplicate_imports_create_one_graph_edge(self) -> None:
        registry = self._registry(
            ("spec_0001", "source.tis.md", "Source"),
            ("spec_0002", "target.tis.md", "Target"),
        )
        self._write_specs(
            {
                "source.tis.md": (
                    "---\n"
                    "import target.tis.md\n"
                    "import target.tis.md\n"
                    "---\n"
                    "# Source\n"
                ),
                "target.tis.md": "# Target\n",
            }
        )

        graph = build_dependency_graph(self.specs_dir, registry)

        self.assertEqual(graph.edges, {("spec_0001", "spec_0002")})
        self.assertEqual(graph.direct_dependencies("spec_0001"), ["spec_0002"])

    def test_reverse_and_transitive_dependency_lookups(self) -> None:
        registry = self._registry(
            ("spec_0001", "a.tis.md", "A"),
            ("spec_0002", "b.tis.md", "B"),
            ("spec_0003", "c.tis.md", "C"),
            ("spec_0004", "d.tis.md", "D"),
        )
        self._write_specs(
            {
                "a.tis.md": "---\nimport b.tis.md\n---\n# A\n",
                "b.tis.md": "---\nimport c.tis.md\n---\n# B\n",
                "c.tis.md": "# C\n",
                "d.tis.md": "---\nimport b.tis.md\n---\n# D\n",
            }
        )

        graph = build_dependency_graph(self.specs_dir, registry)

        self.assertEqual(graph.dependents("spec_0002"), ["spec_0001", "spec_0004"])
        self.assertEqual(
            graph.transitive_dependencies("spec_0001"),
            ["spec_0002", "spec_0003"],
        )

    def test_cycles_report_members_but_not_downstream_nodes(self) -> None:
        registry = self._registry(
            ("spec_0001", "a.tis.md", "A"),
            ("spec_0002", "b.tis.md", "B"),
            ("spec_0003", "downstream.tis.md", "Downstream"),
        )
        self._write_specs(
            {
                "a.tis.md": "---\nimport b.tis.md\n---\n# A\n",
                "b.tis.md": "---\nimport a.tis.md\n---\n# B\n",
                "downstream.tis.md": (
                    "---\nimport a.tis.md\n---\n# Downstream\n"
                ),
            }
        )

        graph = build_dependency_graph(self.specs_dir, registry)

        self.assertEqual(graph.find_cycles(), [["spec_0001", "spec_0002"]])
        self.assertIsNone(graph.to_dict()["topological_order"])
        with self.assertRaises(DependencyCycleError):
            graph.topological_order()

    def test_acyclic_graph_has_dependency_first_topological_order(self) -> None:
        registry = self._registry(
            ("spec_0001", "a.tis.md", "A"),
            ("spec_0002", "b.tis.md", "B"),
            ("spec_0003", "c.tis.md", "C"),
            ("spec_0004", "independent.tis.md", "Independent"),
        )
        self._write_specs(
            {
                "a.tis.md": "---\nimport b.tis.md\n---\n# A\n",
                "b.tis.md": "---\nimport c.tis.md\n---\n# B\n",
                "c.tis.md": "# C\n",
                "independent.tis.md": "# Independent\n",
            }
        )

        graph = build_dependency_graph(self.specs_dir, registry)

        self.assertEqual(
            graph.topological_order(),
            ["spec_0003", "spec_0002", "spec_0001", "spec_0004"],
        )

    def test_graph_serialization_is_deterministic(self) -> None:
        self._write_specs(
            {
                "a.tis.md": (
                    "---\n"
                    "import z.tis.md\n"
                    "import missing.tis.md\n"
                    "---\n"
                    "# A\n"
                ),
                "z.tis.md": "# Z\n",
            }
        )
        first_registry = {
            "spec_0001": {"file": "a.tis.md", "name": "A"},
            "spec_0002": {"file": "z.tis.md", "name": "Z"},
        }
        second_registry = dict(reversed(list(first_registry.items())))

        first = build_dependency_graph(self.specs_dir, first_registry).to_dict()
        second = build_dependency_graph(self.specs_dir, second_registry).to_dict()

        self.assertEqual(
            json.dumps(first, ensure_ascii=False),
            json.dumps(second, ensure_ascii=False),
        )

    def test_build_dependencies_writes_graph_using_registry_ids(self) -> None:
        project = Path(self.temporary_directory.name) / "project"
        (project / ".tis").mkdir(parents=True)
        specs_dir = project / "specs"
        specs_dir.mkdir()
        (specs_dir / "project.tis.md").write_text(
            "---\nimport domain/task.tis.md\n---\n# Project\n",
            encoding="utf-8",
        )
        (specs_dir / "domain").mkdir()
        (specs_dir / "domain" / "task.tis.md").write_text(
            "# Task\n", encoding="utf-8"
        )

        self.assertEqual(build_dependencies(project), 0)
        graph_path = project / ".tis" / "dependency_graph.json"
        graph = json.loads(graph_path.read_text(encoding="utf-8"))

        self.assertEqual(
            graph["edges"],
            [{"from": "spec_0002", "to": "spec_0001"}],
        )
        self.assertEqual(graph["topological_order"], ["spec_0001", "spec_0002"])

    def test_build_dependencies_json_mode_emits_only_machine_readable_graph(self) -> None:
        project = Path(self.temporary_directory.name) / "json-project"
        (project / ".tis").mkdir(parents=True)
        specs_dir = project / "specs"
        specs_dir.mkdir()
        (specs_dir / "task.tis.md").write_text(
            "---\nimport missing.tis.md\n---\n# Task\n",
            encoding="utf-8",
        )
        output = io.StringIO()
        errors = io.StringIO()

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            result = build_dependencies(project, json_output=True)

        self.assertEqual(result, 0)
        graph = json.loads(output.getvalue())
        self.assertEqual(graph["nodes"][0]["name"], "Task")
        self.assertEqual(graph["edges"], [])
        self.assertEqual(len(graph["unresolved_imports"]), 1)
        self.assertIn("Unresolved import", errors.getvalue())

    def test_tis_cli_exposes_json_graph_response(self) -> None:
        project = Path(self.temporary_directory.name) / "cli-project"
        (project / ".tis").mkdir(parents=True)
        specs_dir = project / "specs"
        specs_dir.mkdir()
        (specs_dir / "task.tis.md").write_text("# Task\n", encoding="utf-8")
        output = io.StringIO()

        with patch("tis_core.tis_main.Path.cwd", return_value=project):
            with contextlib.redirect_stdout(output):
                result = tis_main(["build_dependencies", "--json"])

        self.assertEqual(result, 0)
        self.assertEqual(json.loads(output.getvalue())["nodes"][0]["name"], "Task")


if __name__ == "__main__":
    unittest.main()
