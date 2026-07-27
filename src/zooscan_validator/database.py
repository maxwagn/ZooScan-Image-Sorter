from __future__ import annotations

import csv
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

from .models import ImageItem


SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS project (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_path TEXT NOT NULL UNIQUE,
    source_class TEXT NOT NULL,
    suggested_class TEXT NOT NULL,
    is_high_confidence INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    validated_class TEXT,
    reviewer TEXT,
    review_mode TEXT,
    reviewed_at TEXT
);
CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action_group TEXT NOT NULL,
    image_id INTEGER NOT NULL,
    previous_status TEXT NOT NULL,
    previous_class TEXT,
    new_status TEXT NOT NULL,
    new_class TEXT,
    created_at TEXT NOT NULL,
    undone INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(image_id) REFERENCES images(id)
);
CREATE INDEX IF NOT EXISTS idx_images_status ON images(status);
CREATE INDEX IF NOT EXISTS idx_images_class ON images(source_class);
CREATE INDEX IF NOT EXISTS idx_images_class_id ON images(source_class, id);
CREATE INDEX IF NOT EXISTS idx_images_class_status_id ON images(source_class, status, id);
CREATE INDEX IF NOT EXISTS idx_actions_group ON actions(action_group);
"""


class ValidationDatabase:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def transaction(self):
        try:
            yield
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def set_project_value(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO project(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        self.conn.commit()

    def get_project_value(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM project WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def import_images(self, rows: Iterable[tuple[Path, str, str, bool]]) -> int:
        count = 0
        with self.transaction():
            for path, source_class, suggested_class, high_confidence in rows:
                cur = self.conn.execute(
                    """
                    INSERT OR IGNORE INTO images(source_path,source_class,suggested_class,is_high_confidence)
                    VALUES(?,?,?,?)
                    """,
                    (str(path), source_class, suggested_class, int(high_confidence)),
                )
                count += cur.rowcount
        return count

    def classes(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT suggested_class FROM images ORDER BY suggested_class COLLATE NOCASE"
        ).fetchall()
        return [r[0] for r in rows]

    def source_folders(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT source_class FROM images ORDER BY source_class COLLATE NOCASE"
        ).fetchall()
        return [r[0] for r in rows]


    def folder_status_counts(self, source_class: str) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT status, COUNT(*) AS n FROM images WHERE source_class=? GROUP BY status",
            (source_class,),
        ).fetchall()
        result = {"total": sum(int(r["n"]) for r in rows)}
        result.update({str(r["status"]): int(r["n"]) for r in rows})
        result["actionable"] = result.get("pending", 0) + result.get("skipped", 0)
        return result

    def all_folder_status_counts(self) -> dict[str, dict[str, int]]:
        rows = self.conn.execute(
            "SELECT source_class,status,COUNT(*) AS n FROM images GROUP BY source_class,status"
        ).fetchall()
        result: dict[str, dict[str, int]] = {}
        for row in rows:
            folder = str(row["source_class"])
            status = str(row["status"])
            n = int(row["n"])
            entry = result.setdefault(folder, {"total": 0, "actionable": 0})
            entry["total"] += n
            entry[status] = n
            if status in {"pending", "skipped"}:
                entry["actionable"] += n
        return result

    def items_for_folder(self, source_class: str, include_done: bool = False) -> list[ImageItem]:
        sql = "SELECT * FROM images WHERE source_class=?"
        args: list[object] = [source_class]
        if not include_done:
            sql += " AND status IN ('pending','skipped')"
        sql += " ORDER BY id"
        return [self._row_to_item(r) for r in self.conn.execute(sql, args).fetchall()]


    def folder_item_count(self, source_class: str, include_done: bool = False) -> int:
        sql = "SELECT COUNT(*) FROM images WHERE source_class=?"
        args: list[object] = [source_class]
        if not include_done:
            sql += " AND status IN ('pending','skipped')"
        return int(self.conn.execute(sql, args).fetchone()[0])

    def items_for_folder_page(
        self, source_class: str, limit: int, offset: int = 0, include_done: bool = False
    ) -> list[ImageItem]:
        sql = "SELECT * FROM images WHERE source_class=?"
        args: list[object] = [source_class]
        if not include_done:
            sql += " AND status IN ('pending','skipped')"
        sql += " ORDER BY id LIMIT ? OFFSET ?"
        args.extend([limit, offset])
        return [self._row_to_item(r) for r in self.conn.execute(sql, args).fetchall()]


    def item_by_id(self, image_id: int) -> ImageItem | None:
        row = self.conn.execute("SELECT * FROM images WHERE id=?", (image_id,)).fetchone()
        return self._row_to_item(row) if row else None

    def adjacent_item(self, source_class: str, image_id: int, direction: int) -> ImageItem | None:
        if direction >= 0:
            row = self.conn.execute(
                "SELECT * FROM images WHERE source_class=? AND id>? ORDER BY id LIMIT 1",
                (source_class, image_id),
            ).fetchone()
        else:
            row = self.conn.execute(
                "SELECT * FROM images WHERE source_class=? AND id<? ORDER BY id DESC LIMIT 1",
                (source_class, image_id),
            ).fetchone()
        return self._row_to_item(row) if row else None

    def next_actionable_item(self, source_class: str, image_id: int, excluded_ids: Sequence[int] = ()) -> ImageItem | None:
        excluded = set(excluded_ids)
        rows = self.conn.execute(
            "SELECT * FROM images WHERE source_class=? AND id>? AND status IN ('pending','skipped') ORDER BY id LIMIT 32",
            (source_class, image_id),
        ).fetchall()
        for row in rows:
            if int(row['id']) not in excluded:
                return self._row_to_item(row)
        rows = self.conn.execute(
            "SELECT * FROM images WHERE source_class=? AND id<=? AND status IN ('pending','skipped') ORDER BY id LIMIT 32",
            (source_class, image_id),
        ).fetchall()
        for row in rows:
            if int(row['id']) not in excluded:
                return self._row_to_item(row)
        return None

    def items_by_ids(self, image_ids: Sequence[int]) -> list[ImageItem]:
        if not image_ids:
            return []
        marks = ",".join("?" for _ in image_ids)
        rows = self.conn.execute(
            f"SELECT * FROM images WHERE id IN ({marks})", list(image_ids)
        ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def all_items(self, statuses: Sequence[str] | None = None) -> list[ImageItem]:
        sql = "SELECT * FROM images"
        args: list[object] = []
        if statuses:
            marks = ",".join("?" for _ in statuses)
            sql += f" WHERE status IN ({marks})"
            args.extend(statuses)
        sql += " ORDER BY source_class, id"
        return [self._row_to_item(r) for r in self.conn.execute(sql, args).fetchall()]

    def counts(self) -> dict[str, int]:
        rows = self.conn.execute("SELECT status, COUNT(*) AS n FROM images GROUP BY status").fetchall()
        out = {"total": self.conn.execute("SELECT COUNT(*) FROM images").fetchone()[0]}
        out.update({r["status"]: r["n"] for r in rows})
        return out

    def apply_decision(
        self,
        image_ids: Sequence[int],
        status: str,
        validated_class: str | None,
        reviewer: str,
        review_mode: str,
    ) -> str:
        if not image_ids:
            return ""
        now = datetime.now(timezone.utc).isoformat()
        group = f"{now}:{image_ids[0]}:{len(image_ids)}"
        with self.transaction():
            for image_id in image_ids:
                row = self.conn.execute(
                    "SELECT status,validated_class FROM images WHERE id=?", (image_id,)
                ).fetchone()
                if not row:
                    continue
                self.conn.execute(
                    """
                    INSERT INTO actions(action_group,image_id,previous_status,previous_class,new_status,new_class,created_at)
                    VALUES(?,?,?,?,?,?,?)
                    """,
                    (group, image_id, row["status"], row["validated_class"], status, validated_class, now),
                )
                self.conn.execute(
                    """
                    UPDATE images SET status=?,validated_class=?,reviewer=?,review_mode=?,reviewed_at=? WHERE id=?
                    """,
                    (status, validated_class, reviewer, review_mode, now, image_id),
                )
        return group

    def undo_last(self) -> int:
        row = self.conn.execute(
            "SELECT action_group FROM actions WHERE undone=0 ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return 0
        group = row[0]
        actions = self.conn.execute(
            "SELECT * FROM actions WHERE action_group=? AND undone=0 ORDER BY id DESC", (group,)
        ).fetchall()
        with self.transaction():
            for action in actions:
                self.conn.execute(
                    "UPDATE images SET status=?,validated_class=? WHERE id=?",
                    (action["previous_status"], action["previous_class"], action["image_id"]),
                )
            self.conn.execute("UPDATE actions SET undone=1 WHERE action_group=?", (group,))
        return len(actions)

    def export_csv(self, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        rows = self.conn.execute("SELECT * FROM images ORDER BY source_class,id").fetchall()
        fields = [
            "id", "source_path", "source_class", "suggested_class", "is_high_confidence",
            "status", "validated_class", "reviewer", "review_mode", "reviewed_at",
        ]
        with target.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                writer.writerow({field: row[field] for field in fields})

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> ImageItem:
        return ImageItem(
            id=row["id"],
            source_path=Path(row["source_path"]),
            source_class=row["source_class"],
            suggested_class=row["suggested_class"],
            is_high_confidence=bool(row["is_high_confidence"]),
            status=row["status"],
            validated_class=row["validated_class"],
        )
