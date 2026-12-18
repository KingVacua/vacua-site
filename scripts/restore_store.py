#!/usr/bin/env python3
"""Load one JSON backup file into a fresh or empty store.

Usage:
  python scripts/restore_store.py BACKUP_PATH [--replace]

The whole file is checked before the store changes. The command refuses a
missing file, malformed JSON, a wrong schema version, unknown tables, unknown
or missing fields, and a store that already has rows without --replace.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
for _path in (str(SCRIPTS), str(ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import store_backup_lib as backup_lib
from store_backup_lib import BackupFormatError, StoreRefusal


def parse_backup(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        raise BackupFormatError("the backup file is malformed.") from None
    if not isinstance(data, dict):
        raise BackupFormatError("the backup file is malformed.")
    if "schema_version" not in data:
        raise BackupFormatError("the backup file is malformed.")
    version = data.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise BackupFormatError("the backup file has an unsupported schema version.")
    if version != backup_lib.SCHEMA_VERSION:
        raise BackupFormatError("the backup file has an unsupported schema version.")
    created = data.get("created_at")
    if not isinstance(created, str) or not created.strip():
        raise BackupFormatError("the backup file is malformed.")
    tables = data.get("tables")
    backup_lib.validate_tables_document(tables)
    return tables


def run(path: str, replace: bool = False, out=print) -> int:
    source = Path(path).expanduser()
    if not source.exists():
        out("Refused: the backup file is missing.")
        return 1
    if not source.is_file():
        out("Refused: the backup path is not a file.")
        return 1
    try:
        raw = source.read_text(encoding="utf-8")
    except FileNotFoundError:
        out("Refused: the backup file is missing.")
        return 1
    except UnicodeDecodeError:
        out("Refused: the backup file is malformed.")
        return 1
    except OSError:
        out("Refused: could not read the backup file.")
        return 1
    try:
        tables = parse_backup(raw)
    except BackupFormatError as error:
        out("Refused: %s" % error)
        return 1
    try:
        inserted, table_count = backup_lib.restore_tables(tables, replace=replace)
    except BackupFormatError as error:
        out("Refused: %s" % error)
        return 1
    except StoreRefusal as error:
        out("Refused: %s" % error)
        return 1
    except Exception:
        out("Restore failed: could not write the store.")
        return 1
    row_word = "row" if inserted == 1 else "rows"
    table_word = "table" if table_count == 1 else "tables"
    out(
        "Restored %d %s into %d %s from %s."
        % (inserted, row_word, table_count, table_word, source)
    )
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    parser = argparse.ArgumentParser(
        description="Load one JSON backup file into a fresh or empty store."
    )
    parser.add_argument("path", help="input JSON backup path")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="clear the store first if it already has rows",
    )
    args = parser.parse_args(argv)
    return run(args.path, args.replace, out=out)


if __name__ == "__main__":
    raise SystemExit(main())
