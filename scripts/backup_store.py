#!/usr/bin/env python3
"""Write all stored rows to one JSON backup file.

Usage:
  python scripts/backup_store.py OUTPUT_PATH [--overwrite]

The file has schema_version 1, a UTC created_at timestamp and one list of rows
for each stored table. Token fields and the token-only leave_tokens table are
left out. The command prints only counts and the output path.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
for _path in (str(SCRIPTS), str(ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import store_backup_lib as backup_lib
from store_backup_lib import BackupFormatError, BadArguments, StoreRefusal


def _write_json(target: Path, document: dict, overwrite: bool) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=".store-backup-", suffix=".tmp"
    )
    temp_path = Path(temp_name)
    try:
        os.fchmod(descriptor, 0o600)
        handle = os.fdopen(descriptor, "w", encoding="utf-8")
    except Exception:
        os.close(descriptor)
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise
    try:
        with handle:
            json.dump(document, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if not overwrite and target.exists():
            raise FileExistsError(str(target))
        os.replace(temp_path, target)
    except Exception:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise


def run(path: str, overwrite: bool = False, out=print) -> int:
    refusal = backup_lib.unsafe_path_reason(str(path), "output")
    if refusal:
        out(refusal)
        return 1
    target = Path(path).expanduser()
    try:
        info = target.lstat()
    except FileNotFoundError:
        info = None
    except OSError:
        out("Refused: could not use the output path.")
        return 1
    if info is not None:
        if stat.S_ISDIR(info.st_mode):
            out("Refused: the output path is a directory.")
            return 1
        if not stat.S_ISREG(info.st_mode):
            out("Refused: the output path is not a regular file.")
            return 1
        if not overwrite:
            out("Refused: the output file already exists. Pass --overwrite to replace it.")
            return 1
    try:
        tables = backup_lib.read_tables()
    except StoreRefusal as error:
        out("Refused: %s" % error)
        return 1
    except BackupFormatError as error:
        out("Refused: %s" % error)
        return 1
    except Exception:
        out("Refused: could not read the store.")
        return 1
    created_at = backup_lib.utc_now()
    document = {
        "schema_version": backup_lib.SCHEMA_VERSION,
        "created_at": created_at,
        "tables": tables,
        "checksum": backup_lib.document_checksum(
            backup_lib.SCHEMA_VERSION, created_at, tables
        ),
    }
    try:
        _write_json(target, document, overwrite)
    except FileExistsError:
        out("Refused: the output file already exists. Pass --overwrite to replace it.")
        return 1
    except Exception:
        out("Failed: could not write the backup file.")
        return 1
    total = sum(len(rows) for rows in tables.values())
    row_word = "row" if total == 1 else "rows"
    table_word = "table" if len(tables) == 1 else "tables"
    out(
        "Backed up %d %s from %d %s to %s."
        % (total, row_word, len(tables), table_word, target)
    )
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    parser = backup_lib.PlainArgumentParser(
        description="Write all stored rows to one JSON backup file."
    )
    parser.add_argument("path", help="output JSON backup path")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace the output file if it already exists",
    )
    arguments = sys.argv[1:] if argv is None else list(argv)
    try:
        args = parser.parse_args(arguments)
    except BadArguments as error:
        out("Error: %s" % error)
        return 1
    return run(args.path, args.overwrite, out=out)


if __name__ == "__main__":
    raise SystemExit(main())
