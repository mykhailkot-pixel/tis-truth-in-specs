import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tis_core.services.hashed_levels import (
    build_section_snapshots,
    compare_sections,
    load_hashed_levels,
    resolve_section_ids,
    save_hashed_levels,
)


class StableSectionIdTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.specs_dir = self.root / "specs"
        self.specs_dir.mkdir()
        self.spec_path = self.specs_dir / "sample.tis.md"
        self.snapshot_path = self.root / "hashed_levels.json"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def _resolve(self, content: str, previous=None):
        self.spec_path.write_text(content, encoding="utf-8")
        return resolve_section_ids(
            previous or {},
            build_section_snapshots(self.specs_dir),
        )

    def _persist_and_reload(self, snapshots):
        save_hashed_levels(self.snapshot_path, snapshots)
        return load_hashed_levels(self.snapshot_path)

    def test_heading_rename_keeps_id_and_is_reported_as_changed(self) -> None:
        previous = self._persist_and_reload(
            self._resolve("# Main\n\n## Behavior\n\nRules remain the same.\n")
        )
        previous_id = next(iter(previous))

        current = self._resolve(
            "# Main\n\n## Behaviors\n\nRules remain the same.\n",
            previous,
        )

        self.assertEqual(set(current), {previous_id})
        changes = compare_sections(previous, current)
        self.assertEqual([change.status for change in changes], ["changed"])

    def test_content_edit_keeps_id(self) -> None:
        previous = self._persist_and_reload(
            self._resolve("# Main\n\n## Behavior\n\nOld rule.\n")
        )
        previous_id = next(iter(previous))

        current = self._resolve("# Main\n\n## Behavior\n\nUpdated rule.\n", previous)

        self.assertEqual(set(current), {previous_id})
        self.assertEqual(
            [change.status for change in compare_sections(previous, current)],
            ["changed"],
        )

    def test_addition_and_deletion_are_reported_by_id(self) -> None:
        previous = self._persist_and_reload(
            self._resolve(
                "# Main\n\n## Keep\n\nUnchanged.\n\n## Remove\n\nOld section.\n"
            )
        )
        keep_id = next(
            section_id
            for section_id, section in previous.items()
            if section.level_two == "Keep"
        )
        removed_id = next(
            section_id
            for section_id, section in previous.items()
            if section.level_two == "Remove"
        )

        current = self._resolve(
            "# Main\n\n## Keep\n\nUnchanged.\n\n## Add\n\nNew section.\n",
            previous,
        )
        changes = compare_sections(previous, current)

        self.assertEqual(current[keep_id].level_two, "Keep")
        self.assertNotIn(removed_id, current)
        self.assertEqual(
            sorted(change.status for change in changes),
            ["added", "removed"],
        )
        added = next(change for change in changes if change.status == "added")
        self.assertNotIn(added.current.id, previous)

    def test_duplicate_headings_match_using_section_content(self) -> None:
        previous = self._persist_and_reload(
            self._resolve(
                "# Main\n\n"
                "## Item\n\nAlpha has distinct details.\n\n"
                "## Item\n\nBeta has other details.\n"
            )
        )
        alpha_id = next(
            section_id
            for section_id, section in previous.items()
            if "Alpha" in section.content
        )
        beta_id = next(
            section_id
            for section_id, section in previous.items()
            if "Beta" in section.content
        )

        current = self._resolve(
            "# Main\n\n"
            "## Item\n\nBeta has other details.\n\n"
            "## Item\n\nAlpha has revised details.\n",
            previous,
        )

        self.assertIn(beta_id, current)
        self.assertIn(alpha_id, current)
        self.assertEqual(current[beta_id].content.splitlines()[-1], "Beta has other details.")
        self.assertEqual(current[alpha_id].content.splitlines()[-1], "Alpha has revised details.")
        self.assertEqual(
            [change.status for change in compare_sections(previous, current)],
            ["changed"],
        )

    def test_ambiguous_duplicate_sections_are_not_assigned_arbitrary_ids(self) -> None:
        previous = self._persist_and_reload(
            self._resolve(
                "# Main\n\n"
                "## Item\n\nSame text.\n\n"
                "## Item\n\nSame text.\n"
            )
        )

        current = self._resolve("# Main\n\n## Item\n\nSame text.\n", previous)
        changes = compare_sections(previous, current)

        self.assertEqual(len(current), 1)
        self.assertNotIn(next(iter(current)), previous)
        self.assertEqual(
            sorted(change.status for change in changes),
            ["added", "removed", "removed"],
        )

    def test_identical_duplicate_sections_keep_ids_when_counts_match(self) -> None:
        previous = self._persist_and_reload(
            self._resolve(
                "# Main\n\n"
                "## Item\n\nSame text.\n\n"
                "## Item\n\nSame text.\n"
            )
        )

        current = self._resolve(
            "# Main\n\n"
            "## Item\n\nSame text.\n\n"
            "## Item\n\nSame text.\n",
            previous,
        )

        self.assertEqual(set(current), set(previous))
        self.assertEqual(compare_sections(previous, current), [])

    def test_legacy_snapshot_is_migrated_with_a_persistent_id(self) -> None:
        snapshots = self._resolve("# Main\n\n## Behavior\n\nRule.\n")
        save_hashed_levels(self.snapshot_path, snapshots)
        data = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
        for section in data["sections"]:
            section.pop("id")
            section["content"] += "\n"
            section["hash"] = hashlib.sha256(
                section["content"].encode("utf-8")
            ).hexdigest()
        self.snapshot_path.write_text(
            json.dumps(data, indent=4) + "\n",
            encoding="utf-8",
        )

        migrated = load_hashed_levels(self.snapshot_path)
        migrated_id = next(iter(migrated))
        save_hashed_levels(self.snapshot_path, migrated)
        reloaded = load_hashed_levels(self.snapshot_path)
        saved_data = json.loads(self.snapshot_path.read_text(encoding="utf-8"))

        self.assertTrue(migrated_id.startswith("sec_"))
        self.assertFalse(migrated[migrated_id].content.endswith("\n"))
        self.assertEqual(set(reloaded), {migrated_id})
        self.assertIn("id", saved_data["sections"][0])


if __name__ == "__main__":
    unittest.main()
