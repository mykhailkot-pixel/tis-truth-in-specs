from pathlib import Path


def run(directory: Path) -> int:
    tis_dir = directory / ".tis"
    tis_dir.mkdir(exist_ok=True)
    print(f"Initialized {tis_dir}")
    return 0
