from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from .database import ValidationDatabase


def safe_destination(base: Path, class_name: str, source: Path) -> Path:
    class_dir = base / class_name
    class_dir.mkdir(parents=True, exist_ok=True)
    destination = class_dir / source.name
    if not destination.exists():
        return destination
    digest = hashlib.sha1(str(source).encode("utf-8")).hexdigest()[:10]
    return class_dir / f"{source.stem}__{digest}{source.suffix}"


def export_validated_dataset(db: ValidationDatabase, output_dir: Path) -> tuple[int, int]:
    copied = 0
    missing = 0
    output_dir.mkdir(parents=True, exist_ok=True)
    for item in db.all_items(statuses=["accepted", "reclassified"]):
        if not item.validated_class:
            continue
        if not item.source_path.exists():
            missing += 1
            continue
        destination = safe_destination(output_dir, item.validated_class, item.source_path)
        shutil.copy2(item.source_path, destination)
        copied += 1
    db.export_csv(output_dir.parent / "validation.csv")
    return copied, missing
