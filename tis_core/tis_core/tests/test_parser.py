import tempfile
import unittest
from pathlib import Path

from tis_core.parser.parser import read_spec_imports, read_spec_sections


class SpecHeadingTreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.spec_path = Path(self.temporary_directory.name) / "task.tis.md"

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def _parse(self, content: str):
        self.spec_path.write_text(content, encoding="utf-8")
        return read_spec_sections(self.spec_path)

    def test_parser_supports_all_six_heading_levels(self) -> None:
        sections = self._parse(
            "# One\n## Two\n### Three\n#### Four\n##### Five\n###### Six\n"
        )

        self.assertEqual([section.level for section in sections], [1, 2, 3, 4, 5, 6])
        self.assertEqual(
            [section.heading for section in sections],
            ["One", "Two", "Three", "Four", "Five", "Six"],
        )

    def test_heading_parent_is_nearest_preceding_lower_level(self) -> None:
        sections = self._parse(
            "# Root\n"
            "### Skipped child\n"
            "#### Nested\n"
            "## Sibling\n"
            "###### Deep child\n"
        )

        self.assertEqual(
            [section.parent_index for section in sections],
            [None, 0, 1, 0, 3],
        )

    def test_root_heading_has_no_parent(self) -> None:
        sections = self._parse("# First\n## Child\n# Second\n")

        self.assertIsNone(sections[0].parent_index)
        self.assertEqual(sections[1].parent_index, 0)
        self.assertIsNone(sections[2].parent_index)

    def test_imports_are_read_from_metadata_block_only(self) -> None:
        self.spec_path.write_text(
            "---\n"
            "import domain/task.tis.md\n"
            "import ../outside.tis.md\n"
            "import\n"
            "---\n"
            "# Task\n\n"
            "import body/example.tis.md\n",
            encoding="utf-8",
        )

        imports = read_spec_imports(self.spec_path)

        self.assertEqual(
            [(item.path, item.line) for item in imports],
            [
                ("domain/task.tis.md", 2),
                ("../outside.tis.md", 3),
                ("", 4),
            ],
        )


if __name__ == "__main__":
    unittest.main()
