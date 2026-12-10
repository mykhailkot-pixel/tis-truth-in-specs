import re
from dataclasses import dataclass
from pathlib import Path
from typing import List


@dataclass(frozen=True)
class SpecSection:
    level_one: str
    level_two: str
    content: str
    parent_context: str = ""


def read_spec_name(spec_path: Path) -> str:
    for line in spec_path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^#(?!#)\s+(.+?)\s*#*\s*$", line)
        if match:
            return match.group(1).strip()

    raise ValueError(f"Spec file has no level-one heading: {spec_path}")


def read_spec_sections(spec_path: Path) -> List[SpecSection]:
    sections: List[SpecSection] = []
    level_one = None
    level_two = None
    parent_context_lines: List[str] = []
    section_parent_context = ""
    section_lines: List[str] = []

    def finish_section() -> None:
        if level_one is not None and level_two is not None:
            sections.append(
                SpecSection(
                    level_one=level_one,
                    level_two=level_two,
                    parent_context=section_parent_context,
                    content="\n".join(section_lines).rstrip(),
                )
            )

    for line in spec_path.read_text(encoding="utf-8").splitlines():
        level_one_match = re.match(r"^#(?!#)\s+(.+?)\s*#*\s*$", line)
        if level_one_match:
            finish_section()
            level_one = level_one_match.group(1).strip()
            level_two = None
            parent_context_lines = []
            section_parent_context = ""
            section_lines = []
            continue

        level_two_match = re.match(r"^##(?!#)\s+(.+?)\s*#*\s*$", line)
        if level_two_match:
            if level_one is None:
                raise ValueError(
                    f"Level-two heading appears before a level-one heading: {spec_path}"
                )
            finish_section()
            level_two = level_two_match.group(1).strip()
            section_parent_context = "\n".join(parent_context_lines).strip()
            section_lines = [line]
            continue

        if level_two is not None:
            section_lines.append(line)
        elif level_one is not None:
            parent_context_lines.append(line)

    finish_section()
    return sections
