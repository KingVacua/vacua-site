#!/usr/bin/env python3
"""Export confirmed waitlist members to a UTF-8 CSV.

Usage:
  python scripts/export_waitlist.py EXPORT_FOLDER OUTPUT_PATH [--overwrite]
  python scripts/export_waitlist.py EXPORT_FOLDER --out OUTPUT_PATH [--overwrite]

The output must stay inside EXPORT_FOLDER and outside app/. It is never
replaced unless --overwrite is passed. Only the row count and the file path are
printed. Cells are made spreadsheet-safe with the shared helper in
scripts/csv_safe.py.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(SCRIPTS), str(ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from app import store
from csv_safe import public_path_refusal, safe_cell

HEADER = ("email", "created_at", "id")


def write_csv(target: Path, rows: list[tuple[str, str, int]], overwrite: bool) -> None:
    def write_rows(handle) -> None:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        for email, created_at, row_id in rows:
            writer.writerow(
                tuple(safe_cell(cell) for cell in (email, created_at, row_id))
            )

    if overwrite:
        descriptor, temp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=".waitlist-", suffix=".tmp"
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
                write_rows(handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, target)
        except Exception:
            try:
                temp_path.unlink()
            except OSError:
                pass
            raise
        return

    descriptor = os.open(
        str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            write_rows(handle)
    except Exception:
        try:
            target.unlink()
        except OSError:
            pass
        raise


def run(folder: str, path: str, overwrite: bool, out=print) -> int:
    base = Path(folder).expanduser()
    try:
        base = base.resolve()
    except OSError:
        out("Export failed: could not use the export folder.")
        return 1

    raw_target = Path(path).expanduser()
    target = raw_target if raw_target.is_absolute() else base / raw_target
    try:
        plain_target = Path(os.path.abspath(target))
        target = target.resolve()
    except OSError:
        out("Export failed: could not use the output path.")
        return 1

    if target == base or not target.is_relative_to(base):
        out("Refused: the output path is outside the export folder.")
        return 1

    refusal = public_path_refusal(plain_target) or public_path_refusal(target)
    if refusal:
        out(refusal)
        return 1

    if target.is_dir():
        out("Refused: the output path is a directory.")
        return 1

    if target.exists() and not overwrite:
        out("Refused: the output file already exists. Pass --overwrite to replace it.")
        return 1

    try:
        base.mkdir(parents=True, exist_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        out("Export failed: could not make the export folder.")
        return 1

    try:
        rows = store.confirmed_rows()
    except Exception:
        out("Export failed: could not read the waitlist database.")
        return 1

    try:
        write_csv(target, rows, overwrite)
    except FileExistsError:
        out("Refused: the output file already exists. Pass --overwrite to replace it.")
        return 1
    except Exception:
        out("Export failed: could not write the CSV file.")
        return 1

    label = "row" if len(rows) == 1 else "rows"
    out("Exported %d %s to %s" % (len(rows), label, target))
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    parser = argparse.ArgumentParser(
        description="Export confirmed waitlist members to a UTF-8 CSV."
    )
    parser.add_argument(
        "folder",
        nargs="?",
        help="folder the output path must stay inside",
    )
    parser.add_argument(
        "path",
        nargs="?",
        help="output CSV path, inside the folder (a relative name is joined to it)",
    )
    parser.add_argument(
        "--out",
        dest="out_path",
        help="output CSV path, inside the folder",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace the output file if it already exists",
    )
    args = parser.parse_args(argv)
    if not args.folder:
        parser.error("an export folder is required")
    if args.path and args.out_path:
        parser.error("give the output path once, as PATH or --out")
    output_path = args.out_path or args.path
    if not output_path:
        parser.error("an output path is required")
    return run(args.folder, output_path, args.overwrite, out=out)


if __name__ == "__main__":
    sys.exit(main())
