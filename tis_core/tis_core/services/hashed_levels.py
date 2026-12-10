import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple, TypeVar

from tis_core.parser.parser import SpecSection, read_spec_sections


@dataclass(frozen=True)
class SectionSnapshot:
    unit_id: str
    file: str
    level_one: str
    level_two: str
    occurrence: int
    hash: str
    context_hash: str
    content: str


@dataclass(frozen=True)
class SectionChange:
    """Both hashes changing is `modified` with `context_changed` set to true."""

    status: str
    previous: Optional[SectionSnapshot]
    current: Optional[SectionSnapshot]
    content_changed: bool = False
    context_changed: bool = False


_MINIMUM_MATCH_SCORE = 8.0
_MINIMUM_MATCH_MARGIN = 1.0
_MINIMUM_RENAME_SIMILARITY = 0.8
_MatchKey = TypeVar("_MatchKey")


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
            occurrence_key = (
                relative_path,
                section.level_one,
                section.level_two,
            )
            occurrence = occurrences.get(occurrence_key, 0) + 1
            occurrences[occurrence_key] = occurrence
            content = section.content
            snapshots.append(
                SectionSnapshot(
                    unit_id="",
                    file=relative_path,
                    level_one=section.level_one,
                    level_two=section.level_two,
                    occurrence=occurrence,
                    hash=_content_hash(content),
                    context_hash=_context_hash(relative_path, section),
                    content=content,
                )
            )

    return snapshots


def resolve_unit_ids(
    previous: Dict[str, SectionSnapshot], current: List[SectionSnapshot]
) -> Dict[str, SectionSnapshot]:
    remaining_previous = set(previous)
    remaining_current = set(range(len(current)))
    matches: Dict[int, str] = {}

    while remaining_previous and remaining_current:
        previous_best: Dict[str, int] = {}
        for unit_id in sorted(remaining_previous):
            scores = {
                index: _unit_match_score(previous[unit_id], current[index])
                for index in remaining_current
            }
            best = _confident_best(scores)
            if best is not None:
                previous_best[unit_id] = best

        current_best: Dict[int, str] = {}
        for index in sorted(remaining_current):
            scores = {
                unit_id: _unit_match_score(previous[unit_id], current[index])
                for unit_id in remaining_previous
            }
            best = _confident_best(scores)
            if best is not None:
                current_best[index] = best

        resolved = [
            (unit_id, index)
            for unit_id, index in previous_best.items()
            if current_best.get(index) == unit_id
        ]
        if not resolved:
            resolved = _match_identical_duplicates(
                previous,
                current,
                remaining_previous,
                remaining_current,
            )
            if not resolved:
                break

        for unit_id, index in resolved:
            matches[index] = unit_id
            remaining_previous.remove(unit_id)
            remaining_current.remove(index)

    used_ids = set(previous)
    resolved_snapshots: Dict[str, SectionSnapshot] = {}
    for index, snapshot in enumerate(current):
        unit_id = matches.get(index)
        if unit_id is None:
            unit_id = _new_unit_id(used_ids)
        used_ids.add(unit_id)
        resolved_snapshots[unit_id] = replace(snapshot, unit_id=unit_id)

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
    optional_fields = {"unit_id", "context_hash", "id"}
    snapshots: Dict[str, SectionSnapshot] = {}
    for section in sections:
        if (
            not isinstance(section, dict)
            or not required_fields.issubset(section)
            or set(section) - required_fields - optional_fields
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

        stored_hash = section["hash"]
        expected_hash = _content_hash(section["content"])
        if stored_hash != expected_hash:
            raise ValueError(f"Section hash mismatch in hashed levels file: {path}")

        normalized_content = section["content"].rstrip()
        content_hash = _content_hash(normalized_content)
        unit_id = section.get("unit_id")
        if unit_id is None:
            unit_id = section.get("id")
        if unit_id is None:
            unit_id = _legacy_unit_id(
                section["file"],
                section["level_one"],
                section["level_two"],
                section["occurrence"],
                stored_hash,
            )
        context_hash = section.get("context_hash", "")
        if not isinstance(unit_id, str) or not unit_id:
            raise ValueError(f"Invalid unit ID in hashed levels file: {path}")
        if not isinstance(context_hash, str):
            raise ValueError(f"Invalid context hash in hashed levels file: {path}")
        if unit_id in snapshots:
            raise ValueError(f"Duplicate unit ID in hashed levels file: {path}")

        snapshots[unit_id] = SectionSnapshot(
            unit_id=unit_id,
            file=section["file"],
            level_one=section["level_one"],
            level_two=section["level_two"],
            occurrence=section["occurrence"],
            hash=content_hash,
            context_hash=context_hash,
            content=normalized_content,
        )

    return snapshots


def save_hashed_levels(
    path: Path, snapshots: Dict[str, SectionSnapshot]
) -> None:
    sections = [
        asdict(snapshot)
        for _, snapshot in sorted(
            snapshots.items(),
            key=lambda item: (
                item[1].file,
                item[1].level_one,
                item[1].level_two,
                item[1].occurrence,
            ),
        )
    ]
    path.write_text(
        json.dumps({"sections": sections}, indent=4, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def compare_sections(
    previous: Dict[str, SectionSnapshot],
    current: Dict[str, SectionSnapshot],
) -> List[SectionChange]:
    changes: List[SectionChange] = []
    for unit_id in sorted(set(previous) | set(current)):
        old_snapshot = previous.get(unit_id)
        new_snapshot = current.get(unit_id)
        if old_snapshot is None:
            changes.append(SectionChange("added", None, new_snapshot))
            continue
        if new_snapshot is None:
            changes.append(SectionChange("deleted", old_snapshot, None))
            continue

        content_changed = old_snapshot.hash != new_snapshot.hash
        context_changed = bool(
            old_snapshot.context_hash
            and old_snapshot.context_hash != new_snapshot.context_hash
        )
        if content_changed:
            status = "modified"
        elif context_changed:
            status = "context_changed"
        else:
            status = "unchanged"
        changes.append(
            SectionChange(
                status,
                old_snapshot,
                new_snapshot,
                content_changed=content_changed,
                context_changed=context_changed,
            )
        )

    return changes


def _context_hash(file: str, section: SpecSection) -> str:
    context = {
        "file": file,
        "hierarchy": [{"level": 1}, {"level": 2}],
        "parent": {
            "heading": section.level_one,
            "context": section.parent_context,
        },
    }
    serialized = json.dumps(
        context,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _legacy_unit_id(
    file: str,
    level_one: str,
    level_two: str,
    occurrence: int,
    content_hash: str,
) -> str:
    legacy_identity = json.dumps(
        [file, level_one, level_two, occurrence, content_hash],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(legacy_identity.encode("utf-8")).hexdigest()
    return f"unit_legacy_{digest}"


def _unit_match_score(previous: SectionSnapshot, current: SectionSnapshot) -> float:
    score = 0.0
    if previous.file == current.file:
        score += 4
    if previous.level_one == current.level_one:
        score += 2
    if previous.level_two == current.level_two:
        score += 4
    if previous.occurrence == current.occurrence:
        score += 1
    if previous.hash == current.hash:
        score += 6
    if (
        previous.context_hash
        and previous.context_hash == current.context_hash
    ):
        score += 1

    previous_body = _section_body(previous)
    current_body = _section_body(current)
    if previous_body and current_body:
        similarity = SequenceMatcher(
            None,
            previous_body,
            current_body,
            autojunk=False,
        ).ratio()
        if previous.level_two == current.level_two or similarity >= _MINIMUM_RENAME_SIMILARITY:
            score += 6 * similarity
    elif (
        not previous_body
        and not current_body
        and previous.level_two == current.level_two
    ):
        score += 6

    return score


def _confident_best(scores: Dict[_MatchKey, float]) -> Optional[_MatchKey]:
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    if not ranked or ranked[0][1] < _MINIMUM_MATCH_SCORE:
        return None
    if (
        len(ranked) > 1
        and ranked[0][1] - ranked[1][1] < _MINIMUM_MATCH_MARGIN
    ):
        return None
    return ranked[0][0]


def _match_identical_duplicates(
    previous: Dict[str, SectionSnapshot],
    current: List[SectionSnapshot],
    remaining_previous: Set[str],
    remaining_current: Set[int],
) -> List[Tuple[str, int]]:
    previous_groups: Dict[Tuple[str, str, str, str], List[str]] = {}
    current_groups: Dict[Tuple[str, str, str, str], List[int]] = {}

    for unit_id in remaining_previous:
        snapshot = previous[unit_id]
        signature = (
            snapshot.file,
            snapshot.level_one,
            snapshot.level_two,
            snapshot.content,
        )
        previous_groups.setdefault(signature, []).append(unit_id)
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
        old_group.sort(key=lambda unit_id: previous[unit_id].occurrence)
        new_group.sort(key=lambda index: current[index].occurrence)
        matches.extend(zip(old_group, new_group))
    return matches


def _new_unit_id(used_ids: Set[str]) -> str:
    unit_id = f"unit_{uuid.uuid4().hex}"
    while unit_id in used_ids:
        unit_id = f"unit_{uuid.uuid4().hex}"
    return unit_id


def _section_body(snapshot: SectionSnapshot) -> str:
    return "\n".join(snapshot.content.splitlines()[1:]).strip()
