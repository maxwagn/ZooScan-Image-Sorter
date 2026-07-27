from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
IGNORED_NAMES = {"_reports", "run.log", ".DS_Store"}


@dataclass(frozen=True)
class ImageItem:
    id: int
    source_path: Path
    source_class: str
    suggested_class: str
    is_high_confidence: bool
    status: str
    validated_class: str | None

    @property
    def filename(self) -> str:
        return self.source_path.name
