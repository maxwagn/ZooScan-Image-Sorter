from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageChops, ImageEnhance, ImageOps, ImageStat
from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from .cache import cached_thumbnail_path


class ThumbnailSignals(QObject):
    ready = Signal(int, str)
    failed = Signal(int, str)


def _to_display_rgb(image: Image.Image) -> Image.Image:
    """Convert ZooScan images, including 16-bit grayscale, to display-safe RGB."""
    image = ImageOps.exif_transpose(image)

    # Pillow's direct I;16 -> RGB conversion can make useful contrast disappear.
    if image.mode.startswith("I;16") or image.mode in {"I", "F"}:
        gray = image.convert("F")
        extrema = gray.getextrema()
        low, high = float(extrema[0]), float(extrema[1])
        if high > low:
            gray = gray.point(lambda value: (value - low) * 255.0 / (high - low))
        image = gray.convert("L")

    if image.mode == "L":
        # Ignore a small number of extreme pixels when stretching contrast.
        image = ImageOps.autocontrast(image, cutoff=0.5)
        return image.convert("RGB")

    if image.mode not in {"RGB", "RGBA"}:
        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")

    if image.mode == "RGBA":
        background = Image.new("RGB", image.size, "white")
        background.paste(image, mask=image.getchannel("A"))
        image = background

    return image.convert("RGB")


def _crop_zooscan_object(image: Image.Image) -> Image.Image:
    """Crop excess near-white vignette while retaining a small safety margin."""
    if image.width < 8 or image.height < 8:
        return image

    gray = image.convert("L")
    # Difference from a white background. A threshold avoids JPEG/noise speckles.
    difference = ImageChops.difference(gray, Image.new("L", gray.size, 255))
    mask = difference.point(lambda value: 255 if value >= 10 else 0)
    bbox = mask.getbbox()
    if not bbox:
        return image

    left, top, right, bottom = bbox
    width, height = right - left, bottom - top

    # Ignore a detection that is almost the complete frame; it is not useful cropping.
    if width >= image.width * 0.97 and height >= image.height * 0.97:
        return image

    margin = max(6, int(max(width, height) * 0.12))
    left = max(0, left - margin)
    top = max(0, top - margin)
    right = min(image.width, right + margin)
    bottom = min(image.height, bottom + margin)
    return image.crop((left, top, right, bottom))


def create_cached_thumbnail(source_path: Path, target: Path, size: int) -> None:
    """Create a square PNG thumbnail suitable for pale ZooScan objects."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(f".{os.getpid()}.tmp")
    try:
        with Image.open(source_path) as source:
            image = _to_display_rgb(source)
            image = _crop_zooscan_object(image)
            # A mild contrast lift helps pale organisms without changing source data.
            image = ImageEnhance.Contrast(image).enhance(1.12)
            image.thumbnail((size, size), Image.Resampling.LANCZOS)

            canvas = Image.new("RGB", (size, size), (38, 38, 38))
            x = (size - image.width) // 2
            y = (size - image.height) // 2
            canvas.paste(image, (x, y))
            canvas.save(temporary, "PNG", optimize=False)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


class ThumbnailJob(QRunnable):
    """Create a small disk-cached thumbnail. QPixmap stays on the GUI thread."""

    def __init__(self, image_id: int, source_path: Path, cache_root: Path, size: int):
        super().__init__()
        self.image_id = image_id
        self.source_path = source_path
        self.cache_root = cache_root
        self.size = size
        self.signals = ThumbnailSignals()
        # Keep the Python/PySide wrapper alive until the GUI has processed
        # the queued ready/failed signal. Auto-deleting Python QRunnables can
        # race with Shiboken on macOS and cause a native segmentation fault.
        self.setAutoDelete(False)

    @Slot()
    def run(self) -> None:
        target = cached_thumbnail_path(self.cache_root, self.source_path, self.size)
        if target.exists() and target.stat().st_size > 0:
            self.signals.ready.emit(self.image_id, str(target))
            return
        try:
            create_cached_thumbnail(self.source_path, target, self.size)
            self.signals.ready.emit(self.image_id, str(target))
        except Exception as exc:
            self.signals.failed.emit(self.image_id, str(exc))
