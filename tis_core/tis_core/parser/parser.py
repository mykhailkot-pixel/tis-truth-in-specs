import re
from pathlib import Path


def read_spec_name(spec_path: Path) -> str:
    for line in spec_path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^#(?!#)\s+(.+?)\s*#*\s*$", line)
        if match:
            return match.group(1).strip()

    raise ValueError(f"Spec file has no level-one heading: {spec_path}")
