#!/usr/bin/env python3
"""Export ZooScan Validator assignments from a SQLite database."""

from __future__ import annotations

import argparse
import csv
import re
import sqlite3
import sys
from pathlib import Path


IMAGE_NAMES = ("filename", "file_name", "image_name", "image", "path", "filepath", "file_path", "source_path")
GROUP_NAMES = ("assigned_class", "assigned_group", "class", "group_name", "group", "label", "validated_class", "final_class")
STATUS_NAMES = ("status", "validation_status", "validated", "is_validated")
PREDICTED_NAMES = ("predicted_class", "source_class", "prediction", "original_class")


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def first_match(columns, names):
    lookup = {c.lower(): c for c in columns}
    for name in names:
        if name.lower() in lookup:
            return lookup[name.lower()]
    return None


def tables(con):
    return [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )]


def columns(con, table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({q(table)})")]


def choose_table(con, requested=None):
    all_tables = tables(con)
    if requested:
        if requested not in all_tables:
            raise RuntimeError(f"Table {requested!r} not found. Available: {', '.join(all_tables)}")
        return requested
    if "images" in all_tables:
        return "images"
    scored = []
    for table in all_tables:
        cols = columns(con, table)
        score = int(bool(first_match(cols, IMAGE_NAMES))) + int(bool(first_match(cols, GROUP_NAMES)))
        scored.append((score, table))
    scored.sort(reverse=True)
    if scored and scored[0][0]:
        return scored[0][1]
    if len(all_tables) == 1:
        return all_tables[0]
    raise RuntimeError(f"Could not identify the image table. Available: {', '.join(all_tables)}")


def number_from_name(value):
    stem = Path(str(value)).stem
    found = re.findall(r"\d+", stem)
    return found[-1] if found else stem


def validated(value):
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {
        "1", "true", "yes", "validated", "complete", "completed", "done", "approved"
    }


def export_database(database, output, table=None, image_column=None, group_column=None,
                    status_column=None, predicted_column=None, validated_only=False,
                    delimiter=","):
    database = Path(database)
    output = Path(output)
    if not database.exists():
        raise FileNotFoundError(f"Database not found: {database}")

    con = sqlite3.connect(database)
    con.row_factory = sqlite3.Row
    try:
        table = choose_table(con, table)
        cols = columns(con, table)
        image_col = image_column or first_match(cols, IMAGE_NAMES)
        group_col = group_column or first_match(cols, GROUP_NAMES)
        status_col = status_column or first_match(cols, STATUS_NAMES)
        predicted_col = predicted_column or first_match(cols, PREDICTED_NAMES)

        if not image_col:
            raise RuntimeError(f"Could not find the image column. Columns: {', '.join(cols)}")
        if not group_col:
            raise RuntimeError(f"Could not find the assigned-group column. Columns: {', '.join(cols)}")

        selected = [image_col, group_col]
        for col in (predicted_col, status_col):
            if col and col not in selected:
                selected.append(col)

        sql = f"SELECT {', '.join(q(c) for c in selected)} FROM {q(table)} ORDER BY {q(image_col)}"
        rows = con.execute(sql)

        headers = ["image_number", "image_name", "assigned_group"]
        if predicted_col:
            headers.append("predicted_group")
        if status_col:
            headers.append("status")

        output.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        with output.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=headers, delimiter=delimiter)
            writer.writeheader()
            for row in rows:
                status_value = row[status_col] if status_col else None
                if validated_only:
                    if status_col and not validated(status_value):
                        continue
                    if not status_col and row[group_col] in (None, ""):
                        continue

                image_value = "" if row[image_col] is None else str(row[image_col])
                record = {
                    "image_number": number_from_name(image_value),
                    "image_name": Path(image_value).name,
                    "assigned_group": "" if row[group_col] is None else str(row[group_col]),
                }
                if predicted_col:
                    record["predicted_group"] = "" if row[predicted_col] is None else str(row[predicted_col])
                if status_col:
                    record["status"] = "" if status_value is None else str(status_value)
                writer.writerow(record)
                count += 1

        print(f"Exported {count:,} records to {output}")
        print(f"Used table {table!r}, image column {image_col!r}, group column {group_col!r}")
        return count
    finally:
        con.close()


def gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("ZooScan Assignment Exporter")
    root.resizable(False, False)

    db = tk.StringVar()
    out = tk.StringVar()
    only_validated = tk.BooleanVar(value=True)
    use_tsv = tk.BooleanVar(value=False)

    frame = ttk.Frame(root, padding=16)
    frame.grid()

    ttk.Label(frame, text="SQLite database").grid(row=0, column=0, sticky="w")
    ttk.Entry(frame, textvariable=db, width=58).grid(row=1, column=0, padx=(0, 8), pady=(4, 12))

    def pick_db():
        value = filedialog.askopenfilename(
            filetypes=[("SQLite database", "*.sqlite *.sqlite3 *.db"), ("All files", "*")]
        )
        if value:
            db.set(value)
            if not out.get():
                out.set(str(Path(value).with_name("zooscan_assignments.csv")))

    ttk.Button(frame, text="Browse…", command=pick_db).grid(row=1, column=1, pady=(4, 12))

    ttk.Label(frame, text="Output file").grid(row=2, column=0, sticky="w")
    ttk.Entry(frame, textvariable=out, width=58).grid(row=3, column=0, padx=(0, 8), pady=(4, 12))

    def pick_out():
        ext = ".txt" if use_tsv.get() else ".csv"
        value = filedialog.asksaveasfilename(
            defaultextension=ext,
            filetypes=[("CSV", "*.csv"), ("Text", "*.txt"), ("All files", "*")]
        )
        if value:
            out.set(value)

    ttk.Button(frame, text="Browse…", command=pick_out).grid(row=3, column=1, pady=(4, 12))
    ttk.Checkbutton(frame, text="Export validated images only", variable=only_validated).grid(
        row=4, column=0, sticky="w"
    )
    ttk.Checkbutton(frame, text="Tab-separated text instead of CSV", variable=use_tsv).grid(
        row=5, column=0, sticky="w", pady=(0, 12)
    )

    def run():
        try:
            if not db.get() or not out.get():
                raise RuntimeError("Select both a database and an output file.")
            count = export_database(
                db.get(), out.get(),
                validated_only=only_validated.get(),
                delimiter="\t" if use_tsv.get() else ",",
            )
            messagebox.showinfo("Export complete", f"Exported {count:,} records.")
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc))

    ttk.Button(frame, text="Export", command=run).grid(row=6, column=0, columnspan=2, sticky="ew")
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description="Export ZooScan image assignments from SQLite.")
    parser.add_argument("database", nargs="?")
    parser.add_argument("output", nargs="?")
    parser.add_argument("--validated-only", action="store_true")
    parser.add_argument("--tsv", action="store_true")
    parser.add_argument("--table")
    parser.add_argument("--image-column")
    parser.add_argument("--group-column")
    parser.add_argument("--status-column")
    parser.add_argument("--predicted-column")
    args = parser.parse_args()

    if not args.database and not args.output:
        gui()
        return 0
    if not args.database or not args.output:
        parser.error("Provide both DATABASE and OUTPUT, or neither to use the GUI.")

    export_database(
        args.database,
        args.output,
        table=args.table,
        image_column=args.image_column,
        group_column=args.group_column,
        status_column=args.status_column,
        predicted_column=args.predicted_column,
        validated_only=args.validated_only,
        delimiter="\t" if args.tsv else ",",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
