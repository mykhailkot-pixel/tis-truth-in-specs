import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Dict, Optional

from tis_core.commands.build_dependencies import run as build_dependencies
from tis_core.commands.diff import run as run_diff
from tis_core.services.hashed_levels import (
    SectionSnapshot,
    build_section_snapshots,
    compare_sections,
    load_hashed_levels,
    resolve_unit_ids,
    save_hashed_levels,
)


class SemanticUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.specs_dir = self.root / "specs"
        self.specs_dir.mkdir()
        self.spec_path = self.specs_dir / "task.tis.md"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def _candidates(self, content: str):
        self.spec_path.write_text(content, encoding="utf-8")
        return build_section_snapshots(self.specs_dir)

    def _resolve(
        self,
        content: str,
        previous: Optional[Dict[str, SectionSnapshot]] = None,
    ):
        return resolve_unit_ids(previous, self._candidates(content))

    @staticmethod
    def _find(
        snapshots: Dict[str, SectionSnapshot],
        heading: str,
        *,
        level: Optional[int] = None,
        parent_id: Optional[str] = None,
    ) -> SectionSnapshot:
        matches = [
            section
            for section in snapshots.values()
            if section.heading == heading
            and (level is None or section.level == level)
            and (parent_id is None or section.parent_unit_id == parent_id)
        ]
        if len(matches) != 1:
            raise AssertionError(f"Expected one {heading!r} section, got {len(matches)}")
        return matches[0]

    def test_new_sections_receive_unique_unit_ids(self) -> None:
        current = self._resolve(
            "# Task\n\n## Attributes\n\nFields.\n\n## Behavior\n\nRules.\n"
        )

        self.assertEqual(len(current), 3)
        self.assertEqual(len(set(current)), 3)
        self.assertTrue(all(unit_id.startswith("unit_") for unit_id in current))

    def test_editing_content_preserves_id_and_changes_only_content_hash(self) -> None:
        previous = self._resolve("# Task\n\n## Attributes\n\nOld fields.\n")
        unit = self._find(previous, "Attributes")
        current = self._resolve(
            "# Task\n\n## Attributes\n\nUpdated fields.\n", previous
        )

        updated = current[unit.unit_id]
        self.assertNotEqual(unit.hash, updated.hash)
        self.assertEqual(unit.context_hash, updated.context_hash)
        change = next(
            item for item in compare_sections(previous, current)
            if item.current and item.current.unit_id == unit.unit_id
        )
        self.assertEqual(change.status, "modified")
        self.assertTrue(change.content_changed)
        self.assertFalse(change.context_changed)

    def test_heading_rename_preserves_id_when_unambiguous(self) -> None:
        previous = self._resolve("# Task\n\n## Behavior\n\nRules stay the same.\n")
        unit = self._find(previous, "Behavior")
        current = self._resolve(
            "# Task\n\n## Behaviors\n\nRules stay the same.\n", previous
        )

        self.assertIn(unit.unit_id, current)
        self.assertEqual(current[unit.unit_id].heading, "Behaviors")
        changes = compare_sections(previous, current)
        self.assertEqual(
            sorted(change.status for change in changes),
            ["modified", "unchanged"],
        )

    def test_renaming_parent_preserves_id_using_unchanged_child_structure(self) -> None:
        previous = self._resolve(
            "# Task\n\n## Behavior\n\n### Completion\n\nRules.\n"
        )
        parent = self._find(previous, "Behavior")
        child = self._find(previous, "Completion")
        current = self._resolve(
            "# Task\n\n## Behaviors\n\n### Completion\n\nRules.\n", previous
        )

        self.assertIn(parent.unit_id, current)
        self.assertIn(child.unit_id, current)
        self.assertEqual(current[parent.unit_id].heading, "Behaviors")
        self.assertNotEqual(
            current[child.unit_id].context_hash, child.context_hash
        )

    def test_ambiguous_rename_does_not_reuse_existing_ids(self) -> None:
        previous = self._resolve(
            "# Task\n\n## Alpha\n\nShared description.\n\n"
            "## Beta\n\nShared description.\n"
        )
        current = self._resolve(
            "# Task\n\n## Gamma\n\nShared description.\n\n"
            "## Delta\n\nShared description.\n",
            previous,
        )

        old_renamed_units = {
            unit_id for unit_id, section in previous.items() if section.level == 2
        }
        new_renamed_units = {
            unit_id for unit_id, section in current.items() if section.level == 2
        }
        self.assertTrue(old_renamed_units.isdisjoint(new_renamed_units))
        statuses = [change.status for change in compare_sections(previous, current)]
        self.assertEqual(statuses.count("added"), 2)
        self.assertEqual(statuses.count("deleted"), 2)

    def test_adding_unrelated_section_preserves_existing_ids(self) -> None:
        previous = self._resolve(
            "# Task\n\n## Attributes\n\nFields.\n\n## Behavior\n\nRules.\n"
        )
        current = self._resolve(
            "# Task\n\n## Attributes\n\nFields.\n\n"
            "## Validation\n\nInput rules.\n\n"
            "## Behavior\n\nRules.\n",
            previous,
        )

        for heading in ("Task", "Attributes", "Behavior"):
            self.assertEqual(
                self._find(previous, heading).unit_id,
                self._find(current, heading).unit_id,
            )
        added = [
            change for change in compare_sections(previous, current)
            if change.status == "added"
        ]
        self.assertEqual([change.current.heading for change in added], ["Validation"])

    def test_reordering_siblings_preserves_ids_and_context_hashes(self) -> None:
        previous = self._resolve(
            "# Task\n\n## Attributes\n\nFields.\n\n"
            "## Behavior\n\nRules.\n\n"
            "## Constraints\n\nLimits.\n"
        )
        current = self._resolve(
            "# Task\n\n## Constraints\n\nLimits.\n\n"
            "## Attributes\n\nFields.\n\n"
            "## Behavior\n\nRules.\n",
            previous,
        )

        for section in current.values():
            old = self._find(previous, section.heading, level=section.level)
            self.assertEqual(section.unit_id, old.unit_id)
            self.assertEqual(section.context_hash, old.context_hash)
        self.assertTrue(
            all(change.status == "unchanged" for change in compare_sections(previous, current))
        )

    def test_changing_heading_depth_preserves_unit_identity(self) -> None:
        previous = self._resolve(
            "# Task\n\n## Behavior\n\n### Completion\n\nRules.\n"
        )
        behavior = self._find(previous, "Behavior")
        completion = self._find(previous, "Completion")
        current = self._resolve(
            "# Task\n\n## Group\n\n### Behavior\n\n"
            "#### Completion\n\nRules.\n",
            previous,
        )

        updated_behavior = current[behavior.unit_id]
        updated_completion = current[completion.unit_id]
        self.assertEqual(updated_behavior.level, 3)
        self.assertEqual(updated_completion.level, 4)
        self.assertEqual(
            updated_behavior.parent_unit_id, self._find(current, "Group").unit_id
        )
        self.assertNotEqual(updated_behavior.context_hash, behavior.context_hash)
        self.assertNotEqual(updated_completion.context_hash, completion.context_hash)

    def test_repeated_headings_under_different_parents_keep_distinct_ids(self) -> None:
        previous = self._resolve(
            "# Task\n\n"
            "## Left\n\n### Item\n\nLeft item.\n\n"
            "## Right\n\n### Item\n\nRight item.\n"
        )
        left = self._find(previous, "Left")
        right = self._find(previous, "Right")
        left_item = self._find(previous, "Item", parent_id=left.unit_id)
        right_item = self._find(previous, "Item", parent_id=right.unit_id)
        current = self._resolve(
            "# Task\n\n"
            "## Right\n\n### Item\n\nRight item.\n\n"
            "## Left\n\n### Item\n\nLeft item.\n",
            previous,
        )

        self.assertNotEqual(left_item.unit_id, right_item.unit_id)
        self.assertEqual(
            self._find(current, "Item", parent_id=current[self._find(current, "Left").unit_id].unit_id).unit_id,
            left_item.unit_id,
        )
        self.assertEqual(
            self._find(current, "Item", parent_id=current[self._find(current, "Right").unit_id].unit_id).unit_id,
            right_item.unit_id,
        )

    def test_repeated_headings_under_same_parent_match_by_content(self) -> None:
        previous = self._resolve(
            "# Task\n\n## Item\n\nFirst.\n\n## Item\n\nSecond.\n"
        )
        old_items = {
            section.content.splitlines()[-1]: section.unit_id
            for section in previous.values()
            if section.heading == "Item"
        }
        current = self._resolve(
            "# Task\n\n## Item\n\nSecond.\n\n## Item\n\nFirst.\n", previous
        )
        current_items = {
            section.content.splitlines()[-1]: section.unit_id
            for section in current.values()
            if section.heading == "Item"
        }

        self.assertEqual(current_items, old_items)

    def test_context_hash_changes_after_reparenting_only_moved_unit(self) -> None:
        previous = self._resolve(
            "# Task\n\n"
            "## Group A\n\n### Moved\n\nDetails.\n\n"
            "## Group B\n\n### Stable\n\nUnchanged.\n"
        )
        group_a = self._find(previous, "Group A")
        group_b = self._find(previous, "Group B")
        moved = self._find(previous, "Moved")
        stable = self._find(previous, "Stable")
        current = self._resolve(
            "# Task\n\n"
            "## Group A\n\n"
            "## Group B\n\n### Moved\n\nDetails.\n\n"
            "### Stable\n\nUnchanged.\n",
            previous,
        )

        self.assertEqual(current[moved.unit_id].parent_unit_id, group_b.unit_id)
        self.assertNotEqual(current[moved.unit_id].context_hash, moved.context_hash)
        self.assertEqual(current[stable.unit_id].context_hash, stable.context_hash)
        changes = {change.current.unit_id: change for change in compare_sections(previous, current) if change.current}
        self.assertEqual(changes[moved.unit_id].status, "context_changed")
        self.assertEqual(changes[stable.unit_id].status, "unchanged")
        self.assertEqual(current[group_a.unit_id].context_hash, group_a.context_hash)

    def test_parent_context_edit_invalidates_descendants_not_siblings(self) -> None:
        previous = self._resolve(
            "# Task\n\nOriginal root context.\n\n"
            "## Attributes\n\nFields.\n\n## Behavior\n\nRules.\n"
        )
        root = self._find(previous, "Task")
        attributes = self._find(previous, "Attributes")
        behavior = self._find(previous, "Behavior")
        current = self._resolve(
            "# Task\n\nUpdated root context.\n\n"
            "## Attributes\n\nFields.\n\n## Behavior\n\nRules.\n",
            previous,
        )

        self.assertEqual(current[root.unit_id].context_hash, root.context_hash)
        self.assertNotEqual(current[attributes.unit_id].context_hash, attributes.context_hash)
        self.assertNotEqual(current[behavior.unit_id].context_hash, behavior.context_hash)

    def test_deleted_units_are_detected(self) -> None:
        previous = self._resolve("# Task\n\n## Attributes\n\nFields.\n\n## Behavior\n\nRules.\n")
        behavior = self._find(previous, "Behavior")
        current = self._resolve("# Task\n\n## Attributes\n\nFields.\n", previous)

        changes = compare_sections(previous, current)
        deleted = [change for change in changes if change.status == "deleted"]
        self.assertEqual(len(deleted), 1)
        self.assertEqual(deleted[0].previous.unit_id, behavior.unit_id)

    def test_legacy_snapshot_migration_preserves_ids_and_is_idempotent(self) -> None:
        candidates = self._candidates("# Task\n\n## Attributes\n\nFields.\n")
        candidate = next(item for item in candidates if item.heading == "Attributes")
        legacy_path = self.root / "hashed_levels.json"
        old_id = "unit_legacy-existing-id"
        legacy_path.write_text(
            json.dumps(
                {
                    "sections": [
                        {
                            "unit_id": old_id,
                            "file": candidate.file,
                            "level_one": "Task",
                            "level_two": "Attributes",
                            "occurrence": candidate.occurrence,
                            "hash": candidate.hash,
                            "context_hash": "0" * 64,
                            "content": candidate.content,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        previous = load_hashed_levels(legacy_path)
        current = resolve_unit_ids(previous, candidates)
        self.assertIn(old_id, current)
        self.assertEqual(current[old_id].parent_unit_id, self._find(current, "Task").unit_id)
        self.assertTrue(self._find(current, "Task").unit_id.startswith("unit_migrated_"))
        changes = compare_sections(previous, current)
        self.assertEqual(
            sorted(change.status for change in changes),
            ["added", "unchanged"],
        )
        save_hashed_levels(legacy_path, current)
        upgraded_bytes = legacy_path.read_bytes()
        upgraded = json.loads(upgraded_bytes)
        self.assertEqual(
            set(upgraded["sections"][0]),
            {
                "unit_id",
                "file",
                "heading",
                "level",
                "parent_unit_id",
                "occurrence",
                "hash",
                "context_hash",
                "content",
            },
        )
        self.assertTrue(all("level_one" not in item for item in upgraded["sections"]))

        reread = load_hashed_levels(legacy_path)
        repeated = resolve_unit_ids(reread, candidates)
        save_hashed_levels(legacy_path, repeated)
        self.assertEqual(legacy_path.read_bytes(), upgraded_bytes)
        self.assertEqual(set(repeated), set(current))

    def test_parent_references_are_validated(self) -> None:
        snapshot_path = self.root / "invalid.json"
        snapshot_path.write_text(
            json.dumps(
                {
                    "sections": [
                        {
                            "unit_id": "child",
                            "file": "task.tis.md",
                            "heading": "Child",
                            "level": 2,
                            "parent_unit_id": "missing",
                            "occurrence": 1,
                            "hash": "e3b0c44298fc1c149afbf4c8996fb924"
                            "27ae41e4649b934ca495991b7852b855",
                            "context_hash": "0" * 64,
                            "content": "",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        with self.assertRaisesRegex(ValueError, "missing parent"):
            load_hashed_levels(snapshot_path)

    def test_first_build_does_not_report_changes(self) -> None:
        project = self.root / "project"
        (project / ".tis").mkdir(parents=True)
        specs_dir = project / "specs"
        specs_dir.mkdir()
        (specs_dir / "task.tis.md").write_text(
            "# Task\n\n## Attributes\n\nFields.\n", encoding="utf-8"
        )
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            self.assertEqual(build_dependencies(project), 0)

        self.assertNotIn("Added:", output.getvalue())
        snapshot = load_hashed_levels(project / ".tis" / "hashed_levels.json")
        self.assertEqual(len(snapshot), 2)

    def test_diff_command_reports_context_changes_without_saving(self) -> None:
        project = self.root / "project"
        (project / ".tis").mkdir(parents=True)
        specs_dir = project / "specs"
        specs_dir.mkdir()
        spec_path = specs_dir / "task.tis.md"
        spec_path.write_text(
            "# Task\n\nOriginal context.\n\n## Attributes\n\nFields.\n",
            encoding="utf-8",
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build_dependencies(project), 0)
        snapshot_path = project / ".tis" / "hashed_levels.json"
        original_snapshot = snapshot_path.read_bytes()
        spec_path.write_text(
            "# Task\n\nUpdated context.\n\n## Attributes\n\nFields.\n",
            encoding="utf-8",
        )

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(run_diff(project), 0)

        self.assertIn("Context changed:", output.getvalue())
        self.assertEqual(snapshot_path.read_bytes(), original_snapshot)


if __name__ == "__main__":
    unittest.main()
