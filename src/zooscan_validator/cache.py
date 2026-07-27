from __future__ import annotations

import hashlib
from pathlib import Path


def cached_thumbnail_path(cache_root: Path, source: Path, size: int) -> Path:
    try:
        stat = source.stat()
        stamp = f"v3|{source.resolve()}|{stat.st_mtime_ns}|{stat.st_size}|{size}"
    except OSError:
        stamp = f"v3|{source.absolute()}|missing|{size}"
    digest = hashlib.sha256(stamp.encode("utf-8", errors="surrogatepass")).hexdigest()
    return cache_root / str(size) / digest[:2] / f"{digest}.png"
