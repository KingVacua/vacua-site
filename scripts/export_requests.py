#!/usr/bin/env python3
"""Export saved service requests to a UTF-8 CSV.

Usage:
  python scripts/export_requests.py OUTPUT_PATH [--force] [--store STORE_PATH]

The store path comes from STORE_PATH or the DATABASE_URL setting, like
scripts/export_waitlist.py. The output must stay outside app/ and its public
static folder. It is never replaced unless --force is passed. Only the row
count and the file path are printed.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
STATIC_DIR = APP_DIR / "static"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import store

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
            writer.writerow(row)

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
        return store._sqlite_target() or "the SQLite store"
    try:
        parts = urlsplit(dsn)
    except ValueError:
        return "the store database"
    host = parts.hostname or ""
    name = parts.path.lstrip("/")
    if host and name:
        return "%s/%s" % (host, name)
    if host:
        return host
    if name:
        return name
    return "the store database"


def _refused_public_path(target: Path) -> str:
    if target == STATIC_DIR or target.is_relative_to(STATIC_DIR):
        return "Refused: the output path is inside the public static folder."
    if target == APP_DIR or target.is_relative_to(APP_DIR):
        return "Refused: the output path is inside app/."
    return ""


def run(path: str, force: bool = False, out=print) -> int:
    raw_target = Path(path).expanduser()
    try:
        target = raw_target.resolve()
    except OSError:
        out("Export failed: could not use the output path.")
        return 1

    refusal = _refused_public_path(target)
    if refusal:
        out(refusal)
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
    parser.add_argument("path", help="output CSV path, outside app/")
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
    if args.store:
        previous = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = _store_url(args.store)
        try:
            return run(args.path, args.force, out=out)
        finally:
            if previous is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous
    return run(args.path, args.force, out=out)


if __name__ == "__main__":
    sys.exit(main())
