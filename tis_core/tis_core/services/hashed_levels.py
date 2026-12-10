import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from tis_core.parser.parser import read_spec_sections


_MINIMUM_MATCH_SCORE = 8.0
_MINIMUM_MATCH_MARGIN = 1.0
_MINIMUM_RENAME_BODY_SIMILARITY = 0.8


@dataclass(frozen=True)
class SectionSnapshot:
    id: str
    file: str
    level_one: str
    level_two: str
    occurrence: int
    hash: str
    content: str


@dataclass(frozen=True)
class SectionChange:
    status: str
    previous: Optional[SectionSnapshot]
    current: Optional[SectionSnapshot]


def build_section_snapshots(specs_dir: Path) -> List[SectionSnapshot]:
    snapshots: List[SectionSnapshot] = []
    occurrences: Dict[Tuple[str, str, str], int] = {}

    paths = sorted(
        specs_dir.rglob("*.md"),
        key=lambda path: path.relative_to(specs_dir).as_posix(),
    )
    for path in paths:
        relative_path = path.relative_to(specs_dir).as_posix()
        for section in read_spec_sections(path):
            section_key = (relative_path, section.level_one, section.level_two)
            occurrence = occurrences.get(section_key, 0) + 1
            occurrences[section_key] = occurrence
            content = section.content
            snapshots.append(
                SectionSnapshot(
                    id="",
                    file=relative_path,
                    level_one=section.level_one,
                    level_two=section.level_two,
                    occurrence=occurrence,
                    hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                    content=content,
                )
            )

    return snapshots


def resolve_section_ids(
    previous: Dict[str, SectionSnapshot], current: List[SectionSnapshot]
) -> Dict[str, SectionSnapshot]:
    """Reuse IDs only for mutually unique matches with sufficient evidence."""
    remaining_previous = set(previous)
    remaining_current = set(range(len(current)))
    matches: Dict[int, str] = {}

    while remaining_previous and remaining_current:
        previous_best: Dict[str, int] = {}
        for previous_id in sorted(remaining_previous):
            scores = {
                index: _section_match_score(previous[previous_id], current[index])
                for index in remaining_current
            }
            ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
            if (
                ranked[0][1] >= _MINIMUM_MATCH_SCORE
                and (
                    len(ranked) == 1
                    or ranked[0][1] - ranked[1][1] >= _MINIMUM_MATCH_MARGIN
                )
            ):
                previous_best[previous_id] = ranked[0][0]

        current_best: Dict[int, str] = {}
        for index in sorted(remaining_current):
            scores = {
                previous_id: _section_match_score(previous[previous_id], current[index])
                for previous_id in remaining_previous
            }
            ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
            if (
                ranked[0][1] >= _MINIMUM_MATCH_SCORE
                and (
                    len(ranked) == 1
                    or ranked[0][1] - ranked[1][1] >= _MINIMUM_MATCH_MARGIN
                )
            ):
                current_best[index] = ranked[0][0]

        resolved = [
            (previous_id, index)
            for previous_id, index in previous_best.items()
            if current_best.get(index) == previous_id
        ]
        if not resolved:
            resolved = _match_identical_duplicate_sections(
                previous,
                current,
                remaining_previous,
                remaining_current,
            )
            if not resolved:
                break

        for previous_id, index in resolved:
            matches[index] = previous_id
            remaining_previous.remove(previous_id)
            remaining_current.remove(index)

    used_ids = set(previous)
    resolved_snapshots: Dict[str, SectionSnapshot] = {}
    for index, snapshot in enumerate(current):
        section_id = matches.get(index)
        if section_id is None:
            section_id = _new_section_id(used_ids)
        used_ids.add(section_id)
        resolved_snapshots[section_id] = replace(snapshot, id=section_id)

    return resolved_snapshots


def load_hashed_levels(path: Path) -> Dict[str, SectionSnapshot]:
    if not path.exists():
        return {}

    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"sections"}:
        raise ValueError(f"Invalid hashed levels file: {path}")

    sections = data["sections"]
    if not isinstance(sections, list):
        raise ValueError(f"Invalid hashed levels file: {path}")

    required_fields = {
        "file",
        "level_one",
        "level_two",
        "occurrence",
        "hash",
        "content",
    }
    snapshots: Dict[str, SectionSnapshot] = {}
    for section in sections:
        if (
            not isinstance(section, dict)
            or set(section) not in (required_fields, required_fields | {"id"})
            or not isinstance(section.get("file"), str)
            or not isinstance(section.get("level_one"), str)
            or not isinstance(section.get("level_two"), str)
            or not isinstance(section.get("occurrence"), int)
            or isinstance(section.get("occurrence"), bool)
            or section["occurrence"] < 1
            or not isinstance(section.get("hash"), str)
            or not isinstance(section.get("content"), str)
        ):
            raise ValueError(f"Invalid section entry in hashed levels file: {path}")

        section_data = dict(section)
        if "id" not in section_data:
            section_data["id"] = _legacy_section_id(section_data)
        elif not isinstance(section_data["id"], str) or not section_data["id"]:
            raise ValueError(f"Invalid section ID in hashed levels file: {path}")

        snapshot = SectionSnapshot(**section_data)
        expected_hash = hashlib.sha256(snapshot.content.encode("utf-8")).hexdigest()
        if snapshot.hash != expected_hash:
            raise ValueError(f"Section hash mismatch in hashed levels file: {path}")
        normalized_content = snapshot.content.rstrip()
        if normalized_content != snapshot.content:
            snapshot = replace(
                snapshot,
                content=normalized_content,
                hash=hashlib.sha256(normalized_content.encode("utf-8")).hexdigest(),
            )

        if snapshot.id in snapshots:
            raise ValueError(f"Duplicate section ID in hashed levels file: {path}")
        snapshots[snapshot.id] = snapshot

    return snapshots


def save_hashed_levels(path: Path, snapshots: Dict[str, SectionSnapshot]) -> None:
    sections = [
        asdict(snapshot)
        for _, snapshot in sorted(
            snapshots.items(),
            key=lambda item: (
                item[1].file,
                item[1].level_one,
                item[1].level_two,
                item[1].occurrence,
                item[1].id,
            ),
        )
    ]
    path.write_text(
        json.dumps({"sections": sections}, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def compare_sections(
    previous: Dict[str, SectionSnapshot], current: Dict[str, SectionSnapshot]
) -> List[SectionChange]:
    changes: List[SectionChange] = []
    for section_id in sorted(set(previous) | set(current)):
        old_snapshot = previous.get(section_id)
        new_snapshot = current.get(section_id)
        if old_snapshot is None:
            changes.append(SectionChange("added", None, new_snapshot))
        elif new_snapshot is None:
            changes.append(SectionChange("removed", old_snapshot, None))
        elif old_snapshot.hash != new_snapshot.hash:
            changes.append(SectionChange("changed", old_snapshot, new_snapshot))
    return changes


def _section_match_score(previous: SectionSnapshot, current: SectionSnapshot) -> float:
    """Combine structural evidence with body similarity for section candidates."""
    score = 0.0
    if previous.file == current.file:
        score += 4
    if previous.level_one == current.level_one:
        score += 2
    if previous.level_two == current.level_two:
        score += 4

    previous_body = _section_body(previous)
    current_body = _section_body(current)
    if previous_body and current_body:
        body_similarity = SequenceMatcher(
            None, previous_body, current_body, autojunk=False
        ).ratio()
        if (
            previous.level_two == current.level_two
            or body_similarity >= _MINIMUM_RENAME_BODY_SIMILARITY
        ):
            score += 6 * body_similarity
    elif (
        not previous_body
        and not current_body
        and previous.level_two == current.level_two
    ):
        score += 6

    return score


def _match_identical_duplicate_sections(
    previous: Dict[str, SectionSnapshot],
    current: List[SectionSnapshot],
    remaining_previous: Set[str],
    remaining_current: Set[int],
) -> List[Tuple[str, int]]:
    previous_groups: Dict[Tuple[str, str, str, str], List[str]] = {}
    current_groups: Dict[Tuple[str, str, str, str], List[int]] = {}

    for section_id in remaining_previous:
        snapshot = previous[section_id]
        signature = (
            snapshot.file,
            snapshot.level_one,
            snapshot.level_two,
            snapshot.content,
        )
        previous_groups.setdefault(signature, []).append(section_id)

    for index in remaining_current:
        snapshot = current[index]
        signature = (
            snapshot.file,
            snapshot.level_one,
            snapshot.level_two,
            snapshot.content,
        )
        current_groups.setdefault(signature, []).append(index)

    matches: List[Tuple[str, int]] = []
    for signature in previous_groups.keys() & current_groups.keys():
        old_group = previous_groups[signature]
        new_group = current_groups[signature]
        if len(old_group) < 2 or len(old_group) != len(new_group):
            continue

        old_group.sort(key=lambda section_id: previous[section_id].occurrence)
        new_group.sort(key=lambda index: current[index].occurrence)
        matches.extend(zip(old_group, new_group))

    return matches


def _section_body(snapshot: SectionSnapshot) -> str:
    return "\n".join(snapshot.content.splitlines()[1:]).strip()


def _new_section_id(used_ids: Set[str]) -> str:
    section_id = f"sec_{uuid.uuid4().hex}"
    while section_id in used_ids:
        section_id = f"sec_{uuid.uuid4().hex}"
    return section_id


def _legacy_section_id(section: Dict[str, object]) -> str:
    identity = json.dumps(
        [
            section["file"],
            section["level_one"],
            section["level_two"],
            section["occurrence"],
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(f"legacy:{identity}".encode("utf-8")).hexdigest()
    return f"sec_{digest}"
