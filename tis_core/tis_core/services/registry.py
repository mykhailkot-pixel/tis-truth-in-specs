import json
import re
from pathlib import Path
from typing import Dict

from tis_core.parser.parser import read_spec_name


_SPEC_ID_PATTERN = re.compile(r"^spec_(\d+)$")


def load_existing_registry(registry_path: Path) -> Dict[str, Dict[str, str]]:
    if not registry_path.exists():
        return {}

    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    if not isinstance(registry, dict):
        raise ValueError(f"Registry must contain a JSON object: {registry_path}")

    for spec_id, spec in registry.items():
        if (
            not isinstance(spec_id, str)
            or _SPEC_ID_PATTERN.fullmatch(spec_id) is None
            or not isinstance(spec, dict)
            or not isinstance(spec.get("file"), str)
            or not isinstance(spec.get("name"), str)
        ):
            raise ValueError(f"Invalid registry entry for {spec_id!r}: {registry_path}")

    return registry


def build_registry(
    specs_dir: Path, existing: Dict[str, Dict[str, str]]
) -> Dict[str, Dict[str, str]]:
    paths = sorted(
        specs_dir.rglob("*.md"),
        key=lambda path: path.relative_to(specs_dir).as_posix(),
    )
    names = {
        path.relative_to(specs_dir).as_posix(): read_spec_name(path)
        for path in paths
    }

    ids_by_file = {
        spec["file"].replace("\\", "/"): spec_id
        for spec_id, spec in existing.items()
        if spec["file"].replace("\\", "/") in names
    }
    used_ids = set(ids_by_file.values())
    next_candidate = 1
    registry: Dict[str, Dict[str, str]] = {}

    for relative_path, name in names.items():
        spec_id = ids_by_file.get(relative_path)
        if spec_id is None:
            while f"spec_{next_candidate:04d}" in used_ids:
                next_candidate += 1
            spec_id = f"spec_{next_candidate:04d}"
            used_ids.add(spec_id)
            next_candidate += 1

        registry[spec_id] = {"file": relative_path, "name": name}

    return dict(sorted(registry.items(), key=lambda item: int(item[0][5:])))
