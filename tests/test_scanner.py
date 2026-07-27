from pathlib import Path

from zooscan_validator.scanner import canonical_class, discover_images


def test_canonical_class():
    assert canonical_class("Copepoda_99") == ("Copepoda", True)
    assert canonical_class("Copepoda") == ("Copepoda", False)


def test_discover_images(tmp_path: Path):
    folder = tmp_path / "Copepoda_99"
    folder.mkdir()
    (folder / "a.png").write_bytes(b"x")
    (folder / "ignore.txt").write_text("x")
    rows = list(discover_images(tmp_path))
    assert len(rows) == 1
    assert rows[0][1:] == ("Copepoda_99", "Copepoda", True)
