#!/usr/bin/env python3
"""Export saved service requests to a UTF-8 CSV.

Usage:
  python scripts/export_requests.py OUTPUT_PATH [--force] [--store STORE_PATH]
  python scripts/export_requests.py --out OUTPUT_PATH [--force] [--store STORE_PATH]

The store path comes from STORE_PATH or the DATABASE_URL setting, like
scripts/export_waitlist.py. The output must stay outside app/ and its public
static folder. It is never replaced unless --force is passed. Only the row
count and the file path are printed. Cells are made spreadsheet-safe with the
shared helper in scripts/csv_safe.py.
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

HEADER = (
    "created_at",
    "name",
    "email",
    "repository",
    "note",
    "status",
    "intake_state",
    "intake_code",
    "intake_attempted_at",
)


def write_csv(target: Path, rows: list[tuple[str, ...]], force: bool) -> None:
    def write_rows(handle) -> None:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        for row in rows:
            writer.writerow(tuple(safe_cell(cell) for cell in row))

    if force:
        descriptor, temp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=".requests-", suffix=".tmp"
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


def _store_label() -> str:
    dsn = store.dsn()
    if not dsn:
        return "no store path is set"
    if dsn.startswith("sqlite://"):
        target = store._sqlite_target()
        if target and target != ":memory:":
            name = Path(target).name
            if name:
                return name
        return "the SQLite store"
    return "the store database"


def run(path: str, force: bool = False, out=print) -> int:
    raw_target = Path(path).expanduser()
    try:
        plain_target = Path(os.path.abspath(raw_target))
        target = raw_target.resolve()
    except OSError:
        out("Export failed: could not use the output path.")
        return 1

    refusal = public_path_refusal(plain_target) or public_path_refusal(target)
    if refusal:
        out(refusal)
        return 1

    if target.is_dir():
        out("Refused: the output path is a directory.")
        return 1

    if target.exists() and not force:
        out("Refused: the output file already exists. Pass --force to replace it.")
        return 1

    if not store.dsn():
        out("Export failed: no store path is set.")
        return 1
    label = _store_label()
    try:
        rows = store.service_request_export_rows()
    except RuntimeError as error:
        out("Export failed: %s: %s." % (label, error))
        return 1
    except Exception:
        out("Export failed: %s: could not be read." % label)
        return 1

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        out("Export failed: could not make the output folder.")
        return 1

    try:
        write_csv(target, rows, force)
    except FileExistsError:
        out("Refused: the output file already exists. Pass --force to replace it.")
        return 1
    except Exception:
        out("Export failed: could not write the CSV file.")
        return 1

    word = "row" if len(rows) == 1 else "rows"
    out("Exported %d %s to %s" % (len(rows), word, target))
    return 0


def _store_url(value: str) -> str:
    clean = value.strip()
    if "://" in clean:
        return clean
    return "sqlite://" + clean


def main(argv: list[str] | None = None, out=print) -> int:
    parser = argparse.ArgumentParser(
        description="Export saved service requests to a UTF-8 CSV."
    )
    parser.add_argument("path", nargs="?", help="output CSV path, outside app/")
    parser.add_argument(
        "--out",
        dest="out_path",
        help="output CSV path, outside app/",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace the output file if it already exists",
    )
    parser.add_argument(
        "--store",
        help="store path or database address; defaults to DATABASE_URL",
    )
    args = parser.parse_args(argv)
    if args.path and args.out_path:
        parser.error("give the output path once, as PATH or --out")
    output_path = args.out_path or args.path
    if not output_path:
        parser.error("an output path is required")
    if args.store:
        previous = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = _store_url(args.store)
        try:
            return run(output_path, args.force, out=out)
        finally:
            if previous is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous
    return run(output_path, args.force, out=out)


if __name__ == "__main__":
    sys.exit(main())
