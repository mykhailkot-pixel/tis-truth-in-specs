"""Persistence, identity reconciliation, and change detection for spec units."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from tis_core.parser.parser import read_spec_sections


@dataclass(frozen=True)
class SectionSnapshot:
    unit_id: str
    file: str
    heading: str
    level: int
    parent_unit_id: Optional[str]
    occurrence: int
    hash: str
    context_hash: str
    content: str
    legacy_parent_heading: Optional[str] = field(
        default=None, repr=False, compare=False
    )


@dataclass(frozen=True)
class SectionChange:
    status: str
    previous: Optional[SectionSnapshot]
    current: Optional[SectionSnapshot]
    content_changed: bool = False
    context_changed: bool = False


@dataclass(frozen=True)
class _SectionCandidate:
    file: str
    heading: str
    level: int
    parent_index: Optional[int]
    occurrence: int
    hash: str
    content: str


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical_hash(value: object) -> str:
    serialized = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return _hash(serialized)


def _new_unit_id(used_ids: Set[str]) -> str:
    while True:
        unit_id = f"unit_{uuid.uuid4().hex}"
        if unit_id not in used_ids:
            return unit_id


def _legacy_unit_id(
    file: str,
    heading: str,
    level: int,
    occurrence: int,
    content_hash: str,
) -> str:
    identity = {
        "file": file,
        "heading": heading,
        "level": level,
        "occurrence": occurrence,
        "hash": content_hash,
    }
    return f"unit_legacy_{_canonical_hash(identity)[:32]}"


def _migration_unit_id(candidate: _SectionCandidate) -> str:
    identity = {
        "file": candidate.file,
        "heading": candidate.heading,
        "level": candidate.level,
        "occurrence": candidate.occurrence,
        "hash": candidate.hash,
    }
    return f"unit_migrated_{_canonical_hash(identity)[:32]}"


def _section_body(content: str) -> str:
    lines = content.splitlines()
    if lines and lines[0].lstrip().startswith("#"):
        lines = lines[1:]
    return "\n".join(lines).strip()


def _section_context_hash(
    file: str,
    level: int,
    parent_unit_id: Optional[str],
    ancestry: List[SectionSnapshot],
) -> str:
    return _canonical_hash(
        {
            "file": file,
            "level": level,
            "parent_unit_id": parent_unit_id,
            "ancestry": [
                {
                    "unit_id": ancestor.unit_id,
                    "heading": ancestor.heading,
                    "level": ancestor.level,
                    "hash": ancestor.hash,
                    "context_hash": ancestor.context_hash,
                }
                for ancestor in ancestry
            ],
        }
    )


def build_section_snapshots(spec_root: Path) -> List[_SectionCandidate]:
    candidates: List[_SectionCandidate] = []
    for path in sorted(spec_root.rglob("*.tis.md")):
        relative_path = path.relative_to(spec_root).as_posix()
        sections = read_spec_sections(path)
        first_index = len(candidates)
        occurrences: Dict[Tuple[Optional[int], str], int] = {}

        for section in sections:
            parent_index = (
                first_index + section.parent_index
                if section.parent_index is not None
                else None
            )
            occurrence_key = (parent_index, section.heading)
            occurrences[occurrence_key] = occurrences.get(occurrence_key, 0) + 1
            content = section.content.strip()
            candidates.append(
                _SectionCandidate(
                    file=relative_path,
                    heading=section.heading,
                    level=section.level,
                    parent_index=parent_index,
                    occurrence=occurrences[occurrence_key],
                    hash=_hash(content),
                    content=content,
                )
            )
    return candidates


def _parent_heading(
    candidate: _SectionCandidate, candidates: List[_SectionCandidate]
) -> Optional[str]:
    if candidate.parent_index is None:
        return None
    return candidates[candidate.parent_index].heading


def _unit_match_score(
    previous: SectionSnapshot,
    current: _SectionCandidate,
    current_parent_id: Optional[str],
    current_parent_heading: Optional[str],
    previous_sections: Dict[str, SectionSnapshot],
    current_sections: List[_SectionCandidate],
    current_index: int,
) -> float:
    # Legacy H2 entries represented their H1 parent separately. They must not
    # be mistaken for newly materialized H1 units during migration.
    if previous.legacy_parent_heading is not None and current.level != 2:
        return -1

    score = 0.0
    if previous.file == current.file:
        score += 4
    if previous.heading == current.heading:
        score += 4
    if previous.level == current.level:
        score += 1
    if previous.occurrence == current.occurrence:
        score += 0.5
    if previous.hash == current.hash:
        score += 6

    if previous.parent_unit_id is not None:
        if previous.parent_unit_id == current_parent_id:
            score += 5
    elif previous.legacy_parent_heading is not None:
        if previous.legacy_parent_heading == current_parent_heading:
            score += 4
    elif current_parent_id is None:
        score += 4

    old_body = _section_body(previous.content)
    new_body = _section_body(current.content)
    if old_body and new_body:
        similarity = SequenceMatcher(None, old_body, new_body).ratio()
        if previous.heading == current.heading or similarity >= 0.8:
            score += 6 * similarity
    elif not old_body and not new_body and previous.heading == current.heading:
        score += 6

    old_children = Counter(
        (child.level - previous.level, child.heading)
        for child in previous_sections.values()
        if child.parent_unit_id == previous.unit_id
    )
    current_children = Counter(
        (child.level - current.level, child.heading)
        for child in current_sections
        if child.parent_index == current_index
    )
    descendant_count = sum(old_children.values()) + sum(current_children.values())
    if descendant_count:
        shared_count = sum((old_children & current_children).values())
        similarity = 2 * shared_count / descendant_count
        if similarity >= 0.5:
            score += 8 * similarity
    return score


def _confident_best(scores: Dict[str, float]) -> Optional[str]:
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    if not ranked or ranked[0][1] < 12:
        return None
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < 1:
        return None
    return ranked[0][0]


def _match_identical_duplicates(
    previous: Dict[str, SectionSnapshot],
    candidates: List[_SectionCandidate],
    candidate_indices: List[int],
    remaining_previous: Set[str],
    remaining_current: Set[int],
    current_parent_ids: Dict[int, Optional[str]],
) -> List[Tuple[str, int]]:
    old_groups: Dict[Tuple[object, ...], List[str]] = {}
    for unit_id in remaining_previous:
        section = previous[unit_id]
        if section.legacy_parent_heading is not None:
            parent_key: Tuple[object, ...] = (
                "heading",
                section.legacy_parent_heading,
            )
        elif section.parent_unit_id is not None:
            parent_key = ("unit", section.parent_unit_id)
        else:
            parent_key = ("root",)
        key = (
            section.file,
            parent_key,
            section.heading,
            section.level,
            section.content,
        )
        old_groups.setdefault(key, []).append(unit_id)

    current_groups: Dict[Tuple[object, ...], List[int]] = {}
    for index in candidate_indices:
        if index not in remaining_current:
            continue
        candidate = candidates[index]
        parent_id = current_parent_ids.get(index)
        if parent_id is not None:
            parent_keys: List[Tuple[object, ...]] = [("unit", parent_id)]
            parent_heading = _parent_heading(candidate, candidates)
            if parent_heading is not None:
                parent_keys.append(("heading", parent_heading))
        else:
            parent_keys = [("root",)]

        for parent_key in parent_keys:
            key = (
                candidate.file,
                parent_key,
                candidate.heading,
                candidate.level,
                candidate.content,
            )
            current_groups.setdefault(key, []).append(index)

    matches: List[Tuple[str, int]] = []
    matched_previous: Set[str] = set()
    matched_current: Set[int] = set()
    for key in sorted(old_groups, key=repr):
        old_ids = old_groups[key]
        current_indices = current_groups.get(key, [])
        if (
            len(old_ids) != len(current_indices)
            or not old_ids
            or any(unit_id in matched_previous for unit_id in old_ids)
            or any(index in matched_current for index in current_indices)
        ):
            continue
        old_ids.sort(key=lambda unit_id: (previous[unit_id].occurrence, unit_id))
        current_indices.sort(
            key=lambda index: (candidates[index].occurrence, index)
        )
        matches.extend(zip(old_ids, current_indices))
        matched_previous.update(old_ids)
        matched_current.update(current_indices)
    return matches


def resolve_unit_ids(
    previous: Optional[Dict[str, SectionSnapshot]],
    current: List[_SectionCandidate],
) -> Dict[str, SectionSnapshot]:
    previous = previous or {}
    remaining_previous = set(previous)
    current_parent_ids: Dict[int, Optional[str]] = {}
    assigned_ids: Dict[int, str] = {}
    used_ids = set(previous)

    for level in sorted({candidate.level for candidate in current}):
        level_indices = [
            index
            for index, candidate in enumerate(current)
            if candidate.level == level
        ]
        for index in level_indices:
            parent_index = current[index].parent_index
            current_parent_ids[index] = (
                assigned_ids.get(parent_index) if parent_index is not None else None
            )
        scores: Dict[Tuple[str, int], float] = {}
        for index in level_indices:
            candidate = current[index]
            parent_id = (
                assigned_ids.get(candidate.parent_index)
                if candidate.parent_index is not None
                else None
            )
            parent_heading = _parent_heading(candidate, current)
            for unit_id in remaining_previous:
                score = _unit_match_score(
                    previous[unit_id],
                    candidate,
                    parent_id,
                    parent_heading,
                    previous,
                    current,
                    index,
                )
                if score >= 0:
                    scores[(unit_id, index)] = score

        best_current: Dict[int, Optional[str]] = {}
        for index in level_indices:
            best_current[index] = _confident_best(
                {
                    unit_id: score
                    for (unit_id, candidate_index), score in scores.items()
                    if candidate_index == index
                }
            )

        best_previous: Dict[str, Optional[int]] = {}
        for unit_id in remaining_previous:
            ranked = sorted(
                (
                    (score, index)
                    for (candidate_id, index), score in scores.items()
                    if candidate_id == unit_id
                ),
                key=lambda item: (-item[0], item[1]),
            )
            if ranked and ranked[0][0] >= 12:
                if len(ranked) == 1 or ranked[0][0] - ranked[1][0] >= 1:
                    best_previous[unit_id] = ranked[0][1]
                else:
                    best_previous[unit_id] = None
            else:
                best_previous[unit_id] = None

        matched: List[Tuple[str, int]] = []
        for index, unit_id in best_current.items():
            if (
                unit_id is not None
                and best_previous.get(unit_id) == index
                and unit_id in remaining_previous
            ):
                matched.append((unit_id, index))

        for unit_id, index in _match_identical_duplicates(
            previous,
            current,
            level_indices,
            remaining_previous,
            set(level_indices) - {index for _, index in matched},
            current_parent_ids,
        ):
            if unit_id not in {match_id for match_id, _ in matched}:
                matched.append((unit_id, index))

        for unit_id, index in matched:
            assigned_ids[index] = unit_id
            remaining_previous.discard(unit_id)

        migrating_legacy_snapshot = any(
            section.legacy_parent_heading is not None
            for section in previous.values()
        )
        for index in level_indices:
            if index in assigned_ids:
                continue
            candidate = current[index]
            if candidate.level == 1 and migrating_legacy_snapshot:
                unit_id = _migration_unit_id(candidate)
                if unit_id in used_ids:
                    unit_id = _new_unit_id(used_ids)
            else:
                unit_id = _new_unit_id(used_ids)
            assigned_ids[index] = unit_id
            used_ids.add(unit_id)

        for index in level_indices:
            current_parent_ids[index] = (
                assigned_ids.get(current[index].parent_index)
                if current[index].parent_index is not None
                else None
            )

    snapshots_by_index: Dict[int, SectionSnapshot] = {}
    for index, candidate in enumerate(current):
        parent_id = current_parent_ids[index]
        ancestors: List[SectionSnapshot] = []
        parent_index = candidate.parent_index
        while parent_index is not None:
            ancestors.append(snapshots_by_index[parent_index])
            parent_index = current[parent_index].parent_index
        ancestors.reverse()
        context_hash = _section_context_hash(
            candidate.file, candidate.level, parent_id, ancestors
        )
        snapshots_by_index[index] = SectionSnapshot(
            unit_id=assigned_ids[index],
            file=candidate.file,
            heading=candidate.heading,
            level=candidate.level,
            parent_unit_id=parent_id,
            occurrence=candidate.occurrence,
            hash=candidate.hash,
            context_hash=context_hash,
            content=candidate.content,
        )

    resolved = {
        snapshot.unit_id: snapshot for snapshot in snapshots_by_index.values()
    }
    if len(resolved) != len(snapshots_by_index):
        raise ValueError("Section identity resolution produced duplicate unit IDs")
    _validate_parent_links(resolved)
    return resolved


def _validate_parent_links(sections: Dict[str, SectionSnapshot]) -> None:
    for unit_id, section in sections.items():
        if section.parent_unit_id is None:
            continue
        parent = sections.get(section.parent_unit_id)
        if parent is None:
            raise ValueError(
                f"Unit {unit_id!r} references missing parent "
                f"{section.parent_unit_id!r}"
            )
        if parent.file != section.file:
            raise ValueError(f"Unit {unit_id!r} references a parent in another file")
        if parent.level >= section.level:
            raise ValueError(f"Unit {unit_id!r} has a parent at the same or deeper level")

    for unit_id in sections:
        visited: Set[str] = set()
        cursor: Optional[str] = unit_id
        while cursor is not None:
            if cursor in visited:
                raise ValueError(f"Circular parent relationship involving {cursor!r}")
            visited.add(cursor)
            parent = sections[cursor].parent_unit_id
            cursor = parent


def load_hashed_levels(path: Path) -> Dict[str, SectionSnapshot]:
    if not path.exists():
        return {}

    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"sections"}:
        raise ValueError(f"Invalid hashed levels snapshot at {path}")
    if not isinstance(data["sections"], list):
        raise ValueError(f"Invalid sections list in {path}")

    snapshots: Dict[str, SectionSnapshot] = {}
    for section in data["sections"]:
        if not isinstance(section, dict):
            raise ValueError(f"Invalid section entry in {path}")
        common = {"file", "occurrence", "hash", "content"}
        legacy_fields = common | {"level_one", "level_two"}
        current_fields = common | {
            "heading",
            "level",
            "parent_unit_id",
        }
        optional_fields = {"unit_id", "id", "context_hash"}
        keys = set(section)

        if legacy_fields.issubset(keys) and keys - legacy_fields <= optional_fields:
            file = section["file"]
            heading = section["level_two"]
            level = 2
            parent_unit_id = None
            legacy_parent_heading = section["level_one"]
            context_hash = ""
        elif current_fields.issubset(keys) and keys - current_fields <= optional_fields:
            file = section["file"]
            heading = section["heading"]
            level = section["level"]
            parent_unit_id = section["parent_unit_id"]
            legacy_parent_heading = None
            context_hash = section.get("context_hash", "")
        else:
            raise ValueError(f"Invalid section fields in {path}: {sorted(keys)}")

        content = section["content"]
        stored_hash = section["hash"]
        occurrence = section["occurrence"]
        if (
            not isinstance(file, str)
            or not isinstance(heading, str)
            or not isinstance(content, str)
            or not isinstance(stored_hash, str)
            or not isinstance(occurrence, int)
            or isinstance(occurrence, bool)
            or occurrence < 1
            or not isinstance(level, int)
            or isinstance(level, bool)
            or not 1 <= level <= 6
            or (parent_unit_id is not None and not isinstance(parent_unit_id, str))
            or not isinstance(context_hash, str)
        ):
            raise ValueError(f"Invalid section values in {path}")

        normalized_content = content.strip()
        if _hash(normalized_content) != stored_hash:
            raise ValueError(
                f"Content hash mismatch for {file!r} heading {heading!r}"
            )
        unit_id = section.get("unit_id", section.get("id"))
        if unit_id is None:
            unit_id = _legacy_unit_id(
                file, heading, level, occurrence, stored_hash
            )
        if not isinstance(unit_id, str) or not unit_id:
            raise ValueError(f"Invalid unit ID in {path}")
        if unit_id in snapshots:
            raise ValueError(f"Duplicate unit ID {unit_id!r} in {path}")
        if context_hash and (
            len(context_hash) != 64
            or any(character not in "0123456789abcdef" for character in context_hash)
        ):
            raise ValueError(f"Invalid context hash for unit {unit_id!r}")

        snapshots[unit_id] = SectionSnapshot(
            unit_id=unit_id,
            file=file,
            heading=heading,
            level=level,
            parent_unit_id=parent_unit_id,
            occurrence=occurrence,
            hash=stored_hash,
            context_hash=context_hash,
            content=normalized_content,
            legacy_parent_heading=legacy_parent_heading,
        )

    _validate_parent_links(snapshots)
    return snapshots


def save_hashed_levels(
    path: Path, snapshots: Dict[str, SectionSnapshot]
) -> None:
    _validate_parent_links(snapshots)
    ordered = sorted(
        snapshots.values(),
        key=lambda section: (
            section.file,
            section.level,
            section.heading,
            section.occurrence,
            section.unit_id,
        ),
    )
    data = {
        "sections": [
            {
                "unit_id": section.unit_id,
                "file": section.file,
                "heading": section.heading,
                "level": section.level,
                "parent_unit_id": section.parent_unit_id,
                "occurrence": section.occurrence,
                "hash": section.hash,
                "context_hash": section.context_hash,
                "content": section.content,
            }
            for section in ordered
        ]
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def compare_sections(
    previous: Optional[Dict[str, SectionSnapshot]],
    current: Dict[str, SectionSnapshot],
) -> List[SectionChange]:
    previous = previous or {}
    changes: List[SectionChange] = []
    for unit_id in sorted(previous.keys() | current.keys()):
        old = previous.get(unit_id)
        new = current.get(unit_id)
        if old is None:
            changes.append(SectionChange("added", None, new))
        elif new is None:
            changes.append(SectionChange("deleted", old, None))
        else:
            content_changed = old.hash != new.hash
            context_changed = bool(
                old.context_hash
                and new.context_hash
                and old.context_hash != new.context_hash
            )
            if content_changed:
                changes.append(
                    SectionChange(
                        "modified",
                        old,
                        new,
                        content_changed=True,
                        context_changed=context_changed,
                    )
                )
            elif context_changed:
                changes.append(
                    SectionChange(
                        "context_changed",
                        old,
                        new,
                        context_changed=True,
                    )
                )
            else:
                changes.append(SectionChange("unchanged", old, new))
    return changes


def format_change_report(changes: List[SectionChange]) -> str:
    grouped: Dict[str, Dict[str, List[str]]] = {}
    for change in changes:
        if change.status == "unchanged":
            continue
        section = change.current or change.previous
        if section is None:
            continue
        categories = grouped.setdefault(
            section.file,
            {
                "Changed": [],
                "Context changed": [],
                "Added": [],
                "Deleted": [],
            },
        )
        if change.status == "modified":
            assert change.previous is not None and change.current is not None
            if change.previous.heading == change.current.heading:
                label = change.current.heading
            else:
                label = f"{change.previous.heading} → {change.current.heading}"
            if change.context_changed:
                label += " (content and context changed)"
            categories["Changed"].append(label)
        elif change.status == "context_changed":
            categories["Context changed"].append(section.heading)
        elif change.status == "added":
            categories["Added"].append(section.heading)
        elif change.status == "deleted":
            categories["Deleted"].append(section.heading)

    output: List[str] = []
    for file in sorted(grouped):
        categories = grouped[file]
        rendered_categories = [
            f"{name}:\n"
            + "\n".join(f"- {heading}" for heading in sorted(set(headings)))
            for name, headings in categories.items()
            if headings
        ]
        if rendered_categories:
            output.append(f"{file}\n\n" + "\n\n".join(rendered_categories))
    return "\n\n".join(output)
