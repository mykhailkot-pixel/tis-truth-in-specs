import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class SpecSection:
    heading: str
    level: int
    parent_index: Optional[int]
    content: str


@dataclass(frozen=True)
class SpecImport:
    path: str
    line: int


@dataclass
class _HeadingDraft:
    heading: str
    level: int
    parent_index: Optional[int]
    lines: List[str]


_SECTION_HEADING_PATTERN = re.compile(r"^(#{1,6})(?!#)\s+(.+?)\s*#*\s*$")
_IMPORT_PATTERN = re.compile(r"^import(?:[ \t]+(.+?))?[ \t]*$")


def read_spec_name(spec_path: Path) -> str:
    for line in spec_path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^#(?!#)\s+(.+?)\s*#*\s*$", line)
        if match:
            return match.group(1).strip()

    raise ValueError(f"Spec file has no level-one heading: {spec_path}")


def read_spec_imports(spec_path: Path) -> List[SpecImport]:
    lines = spec_path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return []

    imports: List[SpecImport] = []
    for line_number, line in enumerate(lines[1:], start=2):
        if line.strip() == "---":
            break
        match = _IMPORT_PATTERN.fullmatch(line)
        if match is not None:
            imports.append(
                SpecImport(
                    path=(match.group(1) or "").strip(),
                    line=line_number,
                )
            )
    return imports


def read_spec_sections(spec_path: Path) -> List[SpecSection]:
    drafts: List[_HeadingDraft] = []
    heading_stack: List[Tuple[int, int]] = []
    current_index: Optional[int] = None
    for line in spec_path.read_text(encoding="utf-8").splitlines():
        match = _SECTION_HEADING_PATTERN.match(line)
        if match is None:
            if current_index is not None:
                drafts[current_index].lines.append(line)
            continue

        level = len(match.group(1))
        while heading_stack and heading_stack[-1][0] >= level:
            heading_stack.pop()
        parent_index = heading_stack[-1][1] if heading_stack else None
        current_index = len(drafts)
        drafts.append(
            _HeadingDraft(
                heading=match.group(2).strip(),
                level=level,
                parent_index=parent_index,
                lines=[line],
            )
        )
        heading_stack.append((level, current_index))

    return [
        SpecSection(
            heading=draft.heading,
            level=draft.level,
            parent_index=draft.parent_index,
            content="\n".join(draft.lines).rstrip(),
        )
        for draft in drafts
    ]
