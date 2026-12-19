#!/usr/bin/env python3
"""Load one JSON backup file into a fresh or empty store.

Usage:
  python scripts/restore_store.py BACKUP_PATH [--replace]

The whole file is checked before the store changes. The command refuses a
missing file, malformed JSON, a wrong schema version, unknown tables, unknown
or missing fields, and a store that already has rows without --replace.
"""
from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
for _path in (str(SCRIPTS), str(ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import store_backup_lib as backup_lib
from store_backup_lib import BackupFormatError, BadArguments, StoreRefusal


def _parse_document(raw: str, verify_checksum: bool = True) -> dict:
    if not isinstance(raw, str) or not raw.strip():
        raise BackupFormatError("the backup file is empty.")
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        raise BackupFormatError("the backup file is malformed.") from None
    if not isinstance(data, dict):
        raise BackupFormatError("the backup file is malformed.")
    allowed_keys = {"schema_version", "created_at", "tables", "checksum"}
    if any(key not in allowed_keys for key in data):
        raise BackupFormatError("the backup file has unknown top-level fields.")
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
    missing = sorted(name for name in backup_lib.BACKUP_TABLES if name not in tables)
    if missing:
        raise BackupFormatError(
            "the backup file is missing tables: %s." % ", ".join(missing)
        )
    backup_lib.validate_checksum_format(data)
    if verify_checksum:
        backup_lib.verify_checksum(data)
    return data


def parse_backup(raw: str, verify_checksum: bool = True) -> dict:
    return _parse_document(raw, verify_checksum=verify_checksum)["tables"]


def run(path: str, replace: bool = False, out=print) -> int:
    refusal = backup_lib.unsafe_path_reason(str(path), "backup")
    if refusal:
        out(refusal)
        return 1
    source = Path(path).expanduser()
    try:
        info = source.lstat()
    except FileNotFoundError:
        out("Refused: the backup file is missing.")
        return 1
    except OSError:
        out("Refused: could not read the backup file.")
        return 1
    if not stat.S_ISREG(info.st_mode):
        out("Refused: the backup path is not a file.")
        return 1
    if info.st_size == 0:
        out("Refused: the backup file is empty.")
        return 1
    if info.st_size > backup_lib.MAX_BACKUP_BYTES:
        out("Refused: the backup file is too large.")
        return 1
    try:
        with open(source, "rb") as handle:
            payload = handle.read(backup_lib.MAX_BACKUP_BYTES + 1)
    except FileNotFoundError:
        out("Refused: the backup file is missing.")
        return 1
    except OSError:
        out("Refused: could not read the backup file.")
        return 1
    if len(payload) > backup_lib.MAX_BACKUP_BYTES:
        out("Refused: the backup file is too large.")
        return 1
    try:
        raw = payload.decode("utf-8")
    except UnicodeDecodeError:
        out("Refused: the backup file is malformed.")
        return 1
    try:
        document = _parse_document(raw, verify_checksum=False)
        tables = document["tables"]
    except BackupFormatError as error:
        out("Refused: %s" % error)
        return 1
    try:
        inserted, table_count = backup_lib.restore_tables(
            tables,
            replace=replace,
            checksum_check=lambda: backup_lib.verify_checksum(document),
        )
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
    parser = backup_lib.PlainArgumentParser(
        description="Load one JSON backup file into a fresh or empty store."
    )
    parser.add_argument("path", help="input JSON backup path")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="clear the store first if it already has rows",
    )
    arguments = sys.argv[1:] if argv is None else list(argv)
    try:
        args = parser.parse_args(arguments)
    except BadArguments as error:
        out("Error: %s" % error)
        return 1
    return run(args.path, args.replace, out=out)


if __name__ == "__main__":
    raise SystemExit(main())
