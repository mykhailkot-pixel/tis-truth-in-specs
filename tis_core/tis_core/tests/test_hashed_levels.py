import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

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

    def _resolve(self, content: str, previous=None):
        return resolve_unit_ids(previous or {}, self._candidates(content))

    def _save_and_load(self, snapshot_path: Path, snapshots):
        save_hashed_levels(snapshot_path, snapshots)
        return load_hashed_levels(snapshot_path)

    def test_new_sections_receive_unique_unit_ids(self) -> None:
        current = self._resolve(
            "# Task\n\n## Attributes\n\nFields.\n\n## Behavior\n\nRules.\n"
        )

        self.assertEqual(len(current), 2)
        self.assertEqual(len(set(current)), 2)
        self.assertTrue(all(unit_id.startswith("unit_") for unit_id in current))

    def test_content_edit_preserves_unit_id_and_changes_content_hash(self) -> None:
        previous = self._resolve("# Task\n\n## Attributes\n\nOld fields.\n")
        unit_id = next(iter(previous))
        current = self._resolve(
            "# Task\n\n## Attributes\n\nUpdated fields.\n",
            previous,
        )

        self.assertIn(unit_id, current)
        change = compare_sections(previous, current)[0]
        self.assertEqual(change.status, "modified")
        self.assertTrue(change.content_changed)
        self.assertFalse(change.context_changed)
        self.assertNotEqual(previous[unit_id].hash, current[unit_id].hash)

    def test_adding_a_section_preserves_existing_ids(self) -> None:
        previous = self._resolve(
            "# Task\n\n## Attributes\n\nFields.\n\n## Behavior\n\nRules.\n"
        )
        current = self._resolve(
            "# Task\n\n## Attributes\n\nFields.\n\n"
            "## Validation\n\nInput rules.\n\n"
            "## Behavior\n\nRules.\n",
            previous,
        )

        self.assertEqual(
            {section.level_two: unit_id for unit_id, section in previous.items()},
            {
                section.level_two: unit_id
                for unit_id, section in current.items()
                if section.level_two != "Validation"
            },
        )
        added = [change for change in compare_sections(previous, current) if change.status == "added"]
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0].current.level_two, "Validation")

    def test_reordering_sections_preserves_unit_ids_and_context_hashes(self) -> None:
        previous = self._resolve(
            "# Task\n\n## Attributes\n\nFields.\n\n"
            "## Behavior\n\nRules.\n\n"
            "## Constraints\n\nLimits.\n"
        )
        previous_by_heading = {
            section.level_two: (unit_id, section.context_hash)
            for unit_id, section in previous.items()
        }
        current = self._resolve(
            "# Task\n\n## Constraints\n\nLimits.\n\n"
            "## Attributes\n\nFields.\n\n"
            "## Behavior\n\nRules.\n",
            previous,
        )

        for unit_id, section in current.items():
            old_id, old_context_hash = previous_by_heading[section.level_two]
            self.assertEqual(unit_id, old_id)
            self.assertEqual(section.context_hash, old_context_hash)
        self.assertEqual(
            [change.status for change in compare_sections(previous, current)],
            ["unchanged", "unchanged", "unchanged"],
        )

    def test_unambiguous_heading_rename_preserves_unit_id(self) -> None:
        previous = self._resolve(
            "# Task\n\n## Behavior\n\nRules stay the same.\n"
        )
        unit_id = next(iter(previous))
        current = self._resolve(
            "# Task\n\n## Behaviors\n\nRules stay the same.\n",
            previous,
        )

        self.assertEqual(set(current), {unit_id})
        self.assertNotEqual(current[unit_id].hash, previous[unit_id].hash)
        self.assertEqual(current[unit_id].context_hash, previous[unit_id].context_hash)
        change = compare_sections(previous, current)[0]
        self.assertEqual(change.status, "modified")
        self.assertTrue(change.content_changed)
        self.assertFalse(change.context_changed)

    def test_ambiguous_matching_allocates_new_ids(self) -> None:
        previous = self._resolve(
            "# Task\n\n## Alpha\n\nShared description.\n\n"
            "## Beta\n\nShared description.\n"
        )
        current = self._resolve(
            "# Task\n\n## Gamma\n\nShared description.\n\n"
            "## Delta\n\nShared description.\n",
            previous,
        )

        self.assertTrue(set(previous).isdisjoint(current))
        changes = compare_sections(previous, current)
        self.assertEqual(
            sorted(change.status for change in changes),
            ["added", "added", "deleted", "deleted"],
        )

    def test_parent_context_change_changes_only_context_hash(self) -> None:
        previous = self._resolve(
            "# Task\n\nA task is owned by a user.\n\n## Attributes\n\nFields.\n"
        )
        unit_id = next(iter(previous))
        current = self._resolve(
            "# Task\n\nA task is owned by an organization.\n\n"
            "## Attributes\n\nFields.\n",
            previous,
        )

        self.assertEqual(previous[unit_id].hash, current[unit_id].hash)
        self.assertNotEqual(
            previous[unit_id].context_hash,
            current[unit_id].context_hash,
        )
        change = compare_sections(previous, current)[0]
        self.assertEqual(change.status, "context_changed")
        self.assertFalse(change.content_changed)
        self.assertTrue(change.context_changed)

    def test_content_hash_is_independent_of_context_hash(self) -> None:
        previous = self._resolve("# Task\n\n## Attributes\n\nFields.\n")
        unit_id = next(iter(previous))
        current = self._resolve("# Task\n\n## Attributes\n\nUpdated fields.\n", previous)

        self.assertNotEqual(previous[unit_id].hash, current[unit_id].hash)
        self.assertEqual(
            previous[unit_id].context_hash,
            current[unit_id].context_hash,
        )

    def test_unchanged_sections_keep_both_hashes(self) -> None:
        previous = self._resolve("# Task\n\n## Attributes\n\nFields.\n")
        current = self._resolve("# Task\n\n## Attributes\n\nFields.\n", previous)

        self.assertEqual(len(compare_sections(previous, current)), 1)
        change = compare_sections(previous, current)[0]
        self.assertEqual(change.status, "unchanged")
        self.assertFalse(change.content_changed)
        self.assertFalse(change.context_changed)
        unit_id = next(iter(previous))
        self.assertEqual(previous[unit_id].hash, current[unit_id].hash)
        self.assertEqual(
            previous[unit_id].context_hash,
            current[unit_id].context_hash,
        )

    def test_deleted_sections_are_detected(self) -> None:
        previous = self._resolve(
            "# Task\n\n## Attributes\n\nFields.\n\n## Behavior\n\nRules.\n"
        )
        current = self._resolve("# Task\n\n## Attributes\n\nFields.\n", previous)

        changes = compare_sections(previous, current)
        self.assertEqual(
            sorted(change.status for change in changes),
            ["deleted", "unchanged"],
        )
        deleted = next(change for change in changes if change.status == "deleted")
        self.assertEqual(deleted.previous.level_two, "Behavior")

    def test_content_and_context_changes_are_reported_as_one_modified_unit(self) -> None:
        previous = self._resolve(
            "# Task\n\nParent context.\n\n## Attributes\n\nOld fields.\n"
        )
        unit_id = next(iter(previous))
        current = self._resolve(
            "# Task\n\nChanged parent context.\n\n"
            "## Attributes\n\nNew fields.\n",
            previous,
        )

        changes = compare_sections(previous, current)
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0].status, "modified")
        self.assertTrue(changes[0].content_changed)
        self.assertTrue(changes[0].context_changed)
        report = io.StringIO()
        with contextlib.redirect_stdout(report):
            from tis_core.commands.diff import print_section_changes

            print_section_changes(changes)
        self.assertIn("content and context changed", report.getvalue())
        self.assertIn(unit_id, previous)

    def test_legacy_snapshot_migrates_without_false_deletes_or_adds(self) -> None:
        candidates = self._candidates("# Task\n\n## Attributes\n\nFields.\n")
        candidate = candidates[0]
        legacy_path = self.root / "hashed_levels.json"
        legacy_path.write_text(
            json.dumps(
                {
                    "sections": [
                        {
                            "file": candidate.file,
                            "level_one": candidate.level_one,
                            "level_two": candidate.level_two,
                            "occurrence": candidate.occurrence,
                            "hash": candidate.hash,
                            "content": candidate.content,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        previous = load_hashed_levels(legacy_path)
        legacy_id = next(iter(previous))
        current = resolve_unit_ids(previous, candidates)
        changes = compare_sections(previous, current)
        save_hashed_levels(legacy_path, current)
        upgraded = json.loads(legacy_path.read_text(encoding="utf-8"))["sections"][0]

        self.assertTrue(legacy_id.startswith("unit_legacy_"))
        self.assertEqual(set(current), {legacy_id})
        self.assertEqual([change.status for change in changes], ["unchanged"])
        self.assertEqual(upgraded["unit_id"], legacy_id)
        self.assertTrue(upgraded["context_hash"])
        self.assertEqual(upgraded["hash"], candidate.hash)
        self.assertEqual(upgraded["content"], candidate.content)

    def test_old_context_hash_is_migrated_without_forcing_context_change(self) -> None:
        previous = self._resolve("# Task\n\n## Attributes\n\nFields.\n")
        unit_id, snapshot = next(iter(previous.items()))
        legacy = {
            unit_id: SectionSnapshot(
                unit_id=snapshot.unit_id,
                file=snapshot.file,
                level_one=snapshot.level_one,
                level_two=snapshot.level_two,
                occurrence=snapshot.occurrence,
                hash=snapshot.hash,
                context_hash="",
                content=snapshot.content,
            )
        }
        current = self._resolve("# Task\n\n## Attributes\n\nFields.\n", legacy)

        change = compare_sections(legacy, current)[0]
        self.assertEqual(change.status, "unchanged")
        self.assertFalse(change.context_changed)

    def test_diff_command_remains_read_only_with_context_changes(self) -> None:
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

    def test_first_build_does_not_report_changes(self) -> None:
        project = self.root / "project"
        (project / ".tis").mkdir(parents=True)
        specs_dir = project / "specs"
        specs_dir.mkdir()
        (specs_dir / "task.tis.md").write_text(
            "# Task\n\n## Attributes\n\nFields.\n",
            encoding="utf-8",
        )
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            self.assertEqual(build_dependencies(project), 0)

        self.assertNotIn("Added:", output.getvalue())
        snapshot = load_hashed_levels(project / ".tis" / "hashed_levels.json")
        self.assertTrue(all(item.unit_id for item in snapshot.values()))

    def test_context_hash_is_a_sha256_and_not_the_content_hash(self) -> None:
        current = self._resolve("# Task\n\nParent context.\n\n## Attributes\n\nFields.\n")
        snapshot = next(iter(current.values()))

        self.assertEqual(len(snapshot.context_hash), 64)
        self.assertEqual(len(snapshot.hash), 64)
        self.assertNotEqual(snapshot.context_hash, snapshot.hash)
        self.assertEqual(
            snapshot.context_hash,
            hashlib.sha256(
                json.dumps(
                    {
                        "file": snapshot.file,
                        "hierarchy": [{"level": 1}, {"level": 2}],
                        "parent": {
                            "heading": snapshot.level_one,
                            "context": "Parent context.",
                        },
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest(),
        )


if __name__ == "__main__":
    unittest.main()
