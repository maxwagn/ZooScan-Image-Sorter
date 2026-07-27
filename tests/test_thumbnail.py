from pathlib import Path

from zooscan_validator.cache import cached_thumbnail_path


def test_cache_path_changes_with_size(tmp_path: Path):
    image = tmp_path / "sample.jpg"
    image.write_bytes(b"abc")
    cache = tmp_path / "cache"
    assert cached_thumbnail_path(cache, image, 150) != cached_thumbnail_path(cache, image, 200)


def test_cache_path_is_stable(tmp_path: Path):
    image = tmp_path / "sample.jpg"
    image.write_bytes(b"abc")
    cache = tmp_path / "cache"
    assert cached_thumbnail_path(cache, image, 150) == cached_thumbnail_path(cache, image, 150)
