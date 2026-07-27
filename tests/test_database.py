from pathlib import Path

from zooscan_validator.database import ValidationDatabase


def test_decision_and_undo(tmp_path: Path):
    db = ValidationDatabase(tmp_path / "test.sqlite")
    image = tmp_path / "a.png"
    image.write_bytes(b"x")
    db.import_images([(image, "Copepoda_99", "Copepoda", True)])
    item = db.all_items()[0]
    db.apply_decision([item.id], "accepted", "Copepoda", "tester", "batch")
    assert db.all_items()[0].status == "accepted"
    assert db.undo_last() == 1
    assert db.all_items()[0].status == "pending"
    db.close()


def test_adjacent_item_queries_do_not_load_whole_folder(tmp_path):
    from zooscan_validator.database import ValidationDatabase
    db = ValidationDatabase(tmp_path / "validation.sqlite")
    rows = [(tmp_path / f"{i:06}.jpg", "Acari", "Acari", False) for i in range(1000)]
    db.import_images(rows)
    middle = db.items_for_folder_page("Acari", 1, 500, include_done=True)[0]
    assert db.adjacent_item("Acari", middle.id, -1).filename == "000499.jpg"
    assert db.adjacent_item("Acari", middle.id, 1).filename == "000501.jpg"
    db.close()


def test_remove_validation_is_undoable(tmp_path: Path):
    db = ValidationDatabase(tmp_path / "validation.sqlite")
    image = tmp_path / "Acari" / "0001.jpg"
    db.import_images([(image, "Acari", "Acari", True)])
    item = db.items_for_folder("Acari", include_done=True)[0]
    db.apply_decision([item.id], "accepted", "Acari", "tester", "batch")
    db.apply_decision([item.id], "pending", None, "tester", "batch")
    reset = db.item_by_id(item.id)
    assert reset is not None
    assert reset.status == "pending"
    assert reset.validated_class is None
    assert db.undo_last() == 1
    restored = db.item_by_id(item.id)
    assert restored is not None
    assert restored.status == "accepted"
    assert restored.validated_class == "Acari"
    db.close()
