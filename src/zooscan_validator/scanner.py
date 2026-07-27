from __future__ import annotations

from pathlib import Path
from typing import Iterable

from .models import IMAGE_EXTENSIONS, IGNORED_NAMES


def canonical_class(folder_name: str) -> tuple[str, bool]:
    if folder_name.endswith("_99"):
        return folder_name[:-3], True
    return folder_name, False


def discover_images(root: Path) -> Iterable[tuple[Path, str, str, bool]]:
    """Yield image path, source folder, suggested class and confidence flag."""
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Not a directory: {root}")

    for class_dir in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not class_dir.is_dir() or class_dir.name in IGNORED_NAMES or class_dir.name.startswith("."):
            continue
        suggested, high_confidence = canonical_class(class_dir.name)
        for path in sorted(class_dir.rglob("*"), key=lambda p: str(p).lower()):
            if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
                yield path.resolve(), class_dir.name, suggested, high_confidence
