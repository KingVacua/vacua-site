#!/usr/bin/env python3
"""Age out old store rows and erase one customer on request.

Modes:

    python scripts/retention.py --rehearsal
    python scripts/retention.py --live
    python scripts/retention.py --erase <email or request id>

Rules live in ``spec/retention_rules.json``. Each rule has a name, one table
and an age in days. Rehearsal works on a temporary copy of the store and
prints what it would do. Live acts on the real store and updates one GitHub
issue titled ``Retention`` when GitHub settings are present.

The real store is changed only when a valid backup exists for today. Backups
are read and never edited. Output never includes a secret, token, password,
connection string or customer email.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
for _path in (str(ROOT), str(SCRIPTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from app import store

import backup_crypto
import restore_store
import store_backup_lib as backup_lib
from launch_files import BadArguments, PlainArgumentParser

RULES_PATH = ROOT / "spec" / "retention_rules.json"
ISSUE_TITLE = "Retention"
ASSIGNEE = "KingVacua"
MARKER = "<!-- retention -->"
REMOVED_EMAIL = "removed@example.invalid"
REMOVED_NAME = "Removed"
MAX_SETTING_LENGTH = 4096
MAX_BACKUP_BYTES = backup_lib.MAX_BACKUP_BYTES
REFUSE_STORE_MISSING = "Refused: the store is missing."
REFUSE_STORE_SYMLINK = "Refused: the store file is a symlink."
REFUSE_AMBIGUOUS = "Refused: the target matches more than one customer."
REFUSE_NO_BACKUP = "Refused: no backup exists for today."
REFUSE_BACKUP_PATH = (
    "Refused: backup file is a symlink or sits outside the folder."
)
REFUSE_NO_MATCH = "Refused: no customer matches that target."
REFUSE_RULES = "Refused: retention rules are missing or not valid."
REFUSE_STORE_READ = "Refused: the store could not be read."
REFUSE_STORE_WRITE = "Refused: the store could not be written."
REFUSE_TEMP = "Refused: temp folder cannot be written."
REFUSE_ISSUE = "Refused: GitHub issue call failed."
REFUSE_FALLBACK = "Refused: retention could not finish."

ROW_KEYS = {
    "waitlist": ("id",),
    "service_requests": ("id",),
    "audit_runner_state": ("id",),
    "form_refusals": ("id",),
    "mail_sends": ("id",),
    "confirmation_mails": ("email", "sent_at"),
    "request_mails": ("email", "repository", "sent_at"),
    "signup_attempts": ("email", "attempted_at"),
    "request_attempts": ("email", "attempted_at"),
    "address_attempts": ("scope", "address", "attempted_at"),
}

ERASE_TABLES = (
    "waitlist",
    "leave_tokens",
    "service_requests",
    "confirmation_mails",
    "request_mails",
    "signup_attempts",
    "request_attempts",
)

ALLOWED_RULE_KEYS = {
    "name",
    "table",
    "age_days",
    "time_column",
    "action",
    "close_column",
    "strip_columns",
    "clear_columns",
    "marked_column",
    "marked_value",
}


class RetentionRefusal(Exception):
    """One plain refusal line that is safe to print."""

    def __init__(self, line: str):
        super().__init__(line)
        self.line = line


@dataclass
class RetentionResult:
    examined: int
    kept: int
    oldest_kept: str
    removed: dict[str, int] = field(default_factory=dict)
    cleared: dict[str, int] = field(default_factory=dict)
    table_order: tuple[str, ...] = ()
    counted: int = 0


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(stamp: datetime) -> str:
    return (
        stamp.astimezone(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _parse_time(value) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text or len(text) > 64:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _read_setting(source, name: str) -> str:
    try:
        value = source.get(name, "")
    except Exception:
        return ""
    if not isinstance(value, str):
        return ""
    if len(value) > MAX_SETTING_LENGTH:
        return ""
    return value.strip()


def load_rules(path=None) -> list[dict]:
    """Read and check the named age-out rules from one JSON file."""
    target = Path(RULES_PATH if path is None else path)
    try:
        info = target.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise RetentionRefusal(REFUSE_RULES)
        if info.st_size <= 0 or info.st_size > 1_000_000:
            raise RetentionRefusal(REFUSE_RULES)
        raw = target.read_text(encoding="utf-8")
        data = json.loads(raw)
    except RetentionRefusal:
        raise
    except Exception:
        raise RetentionRefusal(REFUSE_RULES) from None
    if not isinstance(data, dict) or data.get("version") != 1:
        raise RetentionRefusal(REFUSE_RULES)
    rules = data.get("rules")
    if not isinstance(rules, list) or not rules:
        raise RetentionRefusal(REFUSE_RULES)
    names = set()
    checked = []
    for rule in rules:
        if not isinstance(rule, dict) or any(key not in ALLOWED_RULE_KEYS for key in rule):
            raise RetentionRefusal(REFUSE_RULES)
        name = rule.get("name")
        table = rule.get("table")
        action = rule.get("action")
        age_days = rule.get("age_days")
        time_column = rule.get("time_column")
        if (
            not isinstance(name, str)
            or not name.strip()
            or name in names
            or not isinstance(table, str)
            or table not in ROW_KEYS
            or action not in ("close_and_strip", "remove", "count_marked_removed")
            or isinstance(age_days, bool)
            or not isinstance(age_days, int)
            or age_days < 0
            or not isinstance(time_column, str)
            or not time_column.strip()
        ):
            raise RetentionRefusal(REFUSE_RULES)
        if action == "close_and_strip":
            close_column = rule.get("close_column")
            strip_columns = rule.get("strip_columns")
            clear_columns = rule.get("clear_columns", [])
            if (
                not isinstance(close_column, str)
                or not close_column.strip()
                or not isinstance(strip_columns, dict)
                or not strip_columns
                or any(
                    not isinstance(column, str)
                    or not column.strip()
                    or not isinstance(value, str)
                    for column, value in strip_columns.items()
                )
                or not isinstance(clear_columns, list)
                or any(not isinstance(column, str) or not column.strip() for column in clear_columns)
            ):
                raise RetentionRefusal(REFUSE_RULES)
        if action == "count_marked_removed":
            marked_column = rule.get("marked_column")
            marked_value = rule.get("marked_value")
            if (
                not isinstance(marked_column, str)
                or not marked_column.strip()
                or not isinstance(marked_value, str)
                or not marked_value.strip()
            ):
                raise RetentionRefusal(REFUSE_RULES)
        names.add(name)
        checked.append(rule)
    return checked


def summary_line(result: RetentionResult) -> str:
    parts = []
    for table in result.table_order:
        bits = []
        cleared = result.cleared.get(table, 0)
        removed = result.removed.get(table, 0)
        if cleared:
            bits.append("%d cleared" % cleared)
        if removed:
            bits.append("%d removed" % removed)
        if bits:
            parts.append("%s %s" % (table, ", ".join(bits)))
    changes = "; ".join(parts) if parts else "none"
    return (
        "Summary: examined %d rows; %s; kept %d rows; oldest kept %s."
        % (result.examined, changes, result.kept, result.oldest_kept)
    )


@contextmanager
def _database(dsn: str):
    old = os.environ.get("DATABASE_URL")
    if dsn is None:
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ["DATABASE_URL"] = dsn
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old


def _check_store_safe(source) -> str:
    """Refuse a missing store, symlink store or unreadable SQLite file."""
    dsn = _read_setting(source, "DATABASE_URL")
    if not dsn:
        raise RetentionRefusal(REFUSE_STORE_MISSING)
    if not dsn.startswith("sqlite://"):
        return dsn
    target = dsn[len("sqlite://") :]
    while target.startswith("//"):
        target = target[1:]
    if target in (":memory:", "/:memory:"):
        return dsn
    if not target or "\x00" in target:
        raise RetentionRefusal(REFUSE_STORE_MISSING)
    raw = target.replace("\\", "/")
    if any(part == ".." for part in raw.split("/")):
        raise RetentionRefusal(REFUSE_STORE_MISSING)
    try:
        absolute = Path(os.path.abspath(target))
    except (OSError, ValueError):
        raise RetentionRefusal(REFUSE_STORE_MISSING) from None
    for part in (absolute, *absolute.parents):
        try:
            if part.is_symlink():
                raise RetentionRefusal(REFUSE_STORE_SYMLINK)
        except OSError:
            raise RetentionRefusal(REFUSE_STORE_MISSING) from None
    try:
        info = absolute.lstat()
    except FileNotFoundError:
        raise RetentionRefusal(REFUSE_STORE_MISSING) from None
    except OSError:
        raise RetentionRefusal(REFUSE_STORE_MISSING) from None
    if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
        raise RetentionRefusal(REFUSE_STORE_MISSING)
    if info.st_size > backup_lib.MAX_STORE_BYTES:
        raise RetentionRefusal(REFUSE_STORE_MISSING)
    try:
        with open(absolute, "rb") as handle:
            header = handle.read(len(backup_lib.SQLITE_HEADER))
    except OSError:
        raise RetentionRefusal(REFUSE_STORE_MISSING) from None
    if header != backup_lib.SQLITE_HEADER:
        raise RetentionRefusal(REFUSE_STORE_MISSING)
    return dsn


def _safe_path(path_text, label: str) -> Path:
    raw = Path(os.path.expanduser(str(path_text)))
    if any(part == ".." for part in raw.parts):
        raise RetentionRefusal(REFUSE_BACKUP_PATH if label == "backup" else REFUSE_STORE_MISSING)
    try:
        absolute = Path(os.path.abspath(str(raw)))
    except (OSError, ValueError):
        raise RetentionRefusal(REFUSE_BACKUP_PATH if label == "backup" else REFUSE_STORE_MISSING) from None
    for part in (absolute, *absolute.parents):
        try:
            if part.is_symlink():
                raise RetentionRefusal(REFUSE_BACKUP_PATH if label == "backup" else REFUSE_STORE_SYMLINK)
        except OSError:
            raise RetentionRefusal(REFUSE_BACKUP_PATH if label == "backup" else REFUSE_STORE_MISSING) from None
    return absolute


def _read_backup_file(folder: Path, path: Path) -> bytes:
    folder_abs = _safe_path(folder, "backup")
    path_abs = _safe_path(path, "backup")
    try:
        if os.path.commonpath([str(folder_abs), str(path_abs)]) != str(folder_abs):
            raise RetentionRefusal(REFUSE_BACKUP_PATH)
    except ValueError:
        raise RetentionRefusal(REFUSE_BACKUP_PATH) from None
    try:
        info = path_abs.lstat()
    except FileNotFoundError:
        raise RetentionRefusal(REFUSE_NO_BACKUP) from None
    except OSError:
        raise RetentionRefusal(REFUSE_BACKUP_PATH) from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise RetentionRefusal(REFUSE_BACKUP_PATH)
    if info.st_size <= 0 or info.st_size > MAX_BACKUP_BYTES:
        raise RetentionRefusal(REFUSE_NO_BACKUP)
    try:
        with open(path_abs, "rb") as handle:
            return handle.read(MAX_BACKUP_BYTES + 1)
    except OSError:
        raise RetentionRefusal(REFUSE_BACKUP_PATH) from None


def _backup_date(document: dict) -> str:
    try:
        stamp = _parse_time(document.get("created_at"))
    except Exception:
        raise RetentionRefusal(REFUSE_NO_BACKUP) from None
    if stamp is None:
        raise RetentionRefusal(REFUSE_NO_BACKUP)
    return stamp.date().isoformat()


def _parse_backup(raw_bytes: bytes) -> dict:
    try:
        raw = raw_bytes.decode("utf-8")
        document = restore_store.parse_document(raw, verify_checksum=True)
    except Exception:
        raise RetentionRefusal(REFUSE_NO_BACKUP) from None
    return document


def _folder_backup(folder_text: str, today: str) -> dict | None:
    folder = _safe_path(folder_text, "backup")
    try:
        info = folder.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        raise RetentionRefusal(REFUSE_BACKUP_PATH) from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise RetentionRefusal(REFUSE_BACKUP_PATH)
    try:
        entries = sorted(folder.iterdir(), key=lambda item: item.name)
    except OSError:
        raise RetentionRefusal(REFUSE_BACKUP_PATH) from None
    for entry in entries:
        if not entry.name.startswith("vacua-store-backup-"):
            continue
        if entry.suffix.lower() != ".json":
            continue
        try:
            entry_info = entry.lstat()
        except OSError:
            raise RetentionRefusal(REFUSE_BACKUP_PATH) from None
        if stat.S_ISLNK(entry_info.st_mode):
            raise RetentionRefusal(REFUSE_BACKUP_PATH)
        if not stat.S_ISREG(entry_info.st_mode):
            continue
        document = _parse_backup(_read_backup_file(folder, entry))
        if _backup_date(document) == today:
            return document
    return None


def _backup_key(source) -> bytes | None:
    try:
        return backup_crypto.key_from_setting(source)
    except backup_crypto.BackupCryptoError:
        return None


def _artifact_backup(client, today: str, source) -> dict | None:
    if client is None:
        return None
    try:
        artifact = client.latest_backup_artifact()
    except Exception:
        return None
    if not isinstance(artifact, dict):
        return None
    created_text = str(artifact.get("created_at", ""))
    if created_text[:10] and created_text[:10] != today:
        return None
    artifact_id = artifact.get("id")
    if isinstance(artifact_id, bool) or not isinstance(artifact_id, int) or artifact_id <= 0:
        return None
    try:
        payload = client.download_artifact(artifact_id)
    except Exception:
        return None
    import store_integrity as integrity

    try:
        raw = integrity._extract_backup_zip(payload, _backup_key(source))
    except Exception:
        return None
    try:
        document = restore_store.parse_document(raw, verify_checksum=True)
    except Exception:
        return None
    if _backup_date(document) != today:
        return None
    return document


def _require_today_backup(
    source,
    now_dt: datetime,
    backup_dir=None,
    backup_file=None,
    github=None,
) -> dict:
    """Return today's valid backup document, or refuse without touching."""
    today = now_dt.astimezone(timezone.utc).date().isoformat()
    folder_text = backup_dir
    if folder_text is None:
        folder_text = _read_setting(source, "RETENTION_BACKUP_DIR")
    if not folder_text:
        folder_text = _read_setting(source, "STORE_INTEGRITY_BACKUP_DIR")
    if not folder_text:
        folder_text = _read_setting(source, "BACKUP_DIR")
    if backup_file is not None:
        folder = Path(folder_text) if folder_text else Path(backup_file).expanduser().parent
        document = _parse_backup(_read_backup_file(folder, Path(backup_file).expanduser()))
        if _backup_date(document) != today:
            raise RetentionRefusal(REFUSE_NO_BACKUP)
        return document
    if folder_text:
        document = _folder_backup(folder_text, today)
        if document is None:
            raise RetentionRefusal(REFUSE_NO_BACKUP)
        return document
    client = github
    if client is None:
        client = _github_client(source)
    document = _artifact_backup(client, today, source)
    if document is None:
        raise RetentionRefusal(REFUSE_NO_BACKUP)
    return document


def _github_client(source):
    """Return the shared GitHub client when settings are present, else None."""
    repository = _read_setting(source, "GITHUB_REPOSITORY")
    token = _read_setting(source, "GH_TOKEN") or _read_setting(source, "GITHUB_TOKEN")
    if not repository or not token:
        return None
    import store_integrity as integrity

    try:
        return integrity._github_from_env(source)
    except Exception:
        raise RetentionRefusal(REFUSE_ISSUE) from None


def _issue_body(mode: str, text: str, now_dt: datetime) -> str:
    return "\n".join(
        (
            MARKER,
            "Updated: %s" % _iso(now_dt),
            "Mode: %s" % mode,
            "",
            text,
        )
    ) + "\n"


def _update_issue(client, mode: str, text: str, now_dt: datetime) -> None:
    if client is None:
        return
    body = _issue_body(mode, text, now_dt)
    try:
        existing = client.find_issue(ISSUE_TITLE)
        if existing is None:
            created = client.create_issue(ISSUE_TITLE, body)
            if not isinstance(created, dict) or not isinstance(created.get("number"), int):
                raise RetentionRefusal(REFUSE_ISSUE)
        else:
            number = existing.get("number") if isinstance(existing, dict) else None
            if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
                raise RetentionRefusal(REFUSE_ISSUE)
            client.update_issue(number, body)
    except RetentionRefusal:
        raise
    except Exception:
        raise RetentionRefusal(REFUSE_ISSUE) from None


def _row_dict(columns, row) -> dict:
    return {name: value for name, value in zip(columns, row)}


def _remove_rows(cur, table: str, rows: list[dict]) -> int:
    keys = ROW_KEYS[table]
    removed = 0
    seen = set()
    for row in rows:
        marker = tuple(row.get(key) for key in keys)
        if marker in seen:
            removed += 1
            continue
        seen.add(marker)
        where = " and ".join("%s = %%s" % key for key in keys)
        cur.execute(
            "delete from %s where %s" % (table, where),
            [row.get(key) for key in keys],
        )
        removed += 1
    return removed


def _ensure_count_table(cur) -> None:
    cur.execute(
        "create table if not exists retention_counts ("
        "rule text primary key, "
        "removed_count integer not null, "
        "updated_at text not null)"
    )


def _add_count(cur, rule_name: str, added: int, now_text: str) -> int:
    _ensure_count_table(cur)
    if added <= 0:
        cur.execute(
            "select removed_count from retention_counts where rule = %s",
            (rule_name,),
        )
        row = cur.fetchone()
        return int(row[0]) if row else 0
    cur.execute(
        "select removed_count from retention_counts where rule = %s",
        (rule_name,),
    )
    row = cur.fetchone()
    if row is None:
        total = added
        cur.execute(
            "insert into retention_counts (rule, removed_count, updated_at)"
            " values (%s, %s, %s)",
            (rule_name, total, now_text),
        )
    else:
        total = int(row[0]) + added
        cur.execute(
            "update retention_counts set removed_count = %s, updated_at = %s"
            " where rule = %s",
            (total, now_text, rule_name),
        )
    return total


def _apply_rules(rules: list[dict], now_dt: datetime) -> RetentionResult:
    """Apply every rule in one transaction and return the counts."""
    now_text = _iso(now_dt)
    examined = 0
    removed: dict[str, int] = {}
    cleared: dict[str, int] = {}
    order = tuple(rule["table"] for rule in rules)
    oldest: datetime | None = None
    counted = 0
    try:
        with store._connect() as conn:
            with conn.cursor() as cur:
                for rule in rules:
                    table = rule["table"]
                    time_column = rule["time_column"]
                    action = rule["action"]
                    if action == "remove":
                        columns = list(dict.fromkeys(
                            [*ROW_KEYS[table], time_column]
                        ))
                        names = ", ".join(columns)
                        cur.execute("select %s from %s" % (names, table))
                        rows = [
                            _row_dict(columns, row) for row in cur.fetchall()
                        ]
                        examined += len(rows)
                        cutoff = now_dt - timedelta(days=rule["age_days"])
                        qualifying = []
                        for row in rows:
                            stamp = _parse_time(row.get(time_column))
                            if stamp is not None and stamp <= cutoff:
                                qualifying.append(row)
                        if qualifying:
                            count = _remove_rows(cur, table, qualifying)
                            if count:
                                removed[table] = removed.get(table, 0) + count
                    elif action == "close_and_strip":
                        strip = rule["strip_columns"]
                        clear = rule.get("clear_columns", [])
                        close_column = rule["close_column"]
                        columns = list(dict.fromkeys(
                            [
                                *ROW_KEYS[table],
                                time_column,
                                close_column,
                                *strip.keys(),
                                *clear,
                            ]
                        ))
                        names = ", ".join(columns)
                        cur.execute("select %s from %s" % (names, table))
                        rows = [
                            _row_dict(columns, row) for row in cur.fetchall()
                        ]
                        examined += len(rows)
                        cutoff = now_dt - timedelta(days=rule["age_days"])
                        changed = 0
                        for row in rows:
                            stamp = _parse_time(row.get(time_column))
                            if stamp is None or stamp > cutoff:
                                continue
                            needs_change = row.get(close_column) is None
                            if not needs_change:
                                for column, value in strip.items():
                                    if row.get(column) != value:
                                        needs_change = True
                                        break
                            if not needs_change:
                                for column in clear:
                                    if row.get(column) is not None:
                                        needs_change = True
                                        break
                            if not needs_change:
                                continue
                            sets = ["%s = %%s" % close_column]
                            values = [
                                row.get(close_column)
                                if row.get(close_column) is not None
                                else now_dt
                            ]
                            for column, value in strip.items():
                                sets.append("%s = %%s" % column)
                                values.append(value)
                            for column in clear:
                                sets.append("%s = %%s" % column)
                                values.append(None)
                            values.extend(row.get(key) for key in ROW_KEYS[table])
                            where = " and ".join(
                                "%s = %%s" % key for key in ROW_KEYS[table]
                            )
                            cur.execute(
                                "update %s set %s where %s"
                                % (table, ", ".join(sets), where),
                                values,
                            )
                            changed += 1
                        if changed:
                            cleared[table] = cleared.get(table, 0) + changed
                    elif action == "count_marked_removed":
                        marked_column = rule["marked_column"]
                        marked_value = rule["marked_value"].strip().lower()
                        columns = list(dict.fromkeys(
                            [*ROW_KEYS[table], time_column, marked_column]
                        ))
                        names = ", ".join(columns)
                        cur.execute("select %s from %s" % (names, table))
                        rows = [
                            _row_dict(columns, row) for row in cur.fetchall()
                        ]
                        examined += len(rows)
                        qualifying = [
                            row
                            for row in rows
                            if str(row.get(marked_column) or "").strip().lower()
                            == marked_value
                        ]
                        count = _remove_rows(cur, table, qualifying) if qualifying else 0
                        if count:
                            removed[table] = removed.get(table, 0) + count
                        counted = _add_count(cur, rule["name"], count, now_text)
                for table in order:
                    time_column = next(
                        rule["time_column"] for rule in rules if rule["table"] == table
                    )
                    cur.execute(
                        "select %s from %s" % (time_column, table)
                    )
                    for (value,) in cur.fetchall():
                        stamp = _parse_time(value)
                        if stamp is not None and (oldest is None or stamp < oldest):
                            oldest = stamp
    except RetentionRefusal:
        raise
    except Exception as error:
        raise RetentionRefusal(REFUSE_STORE_READ) from error
    total_removed = sum(removed.values())
    kept = examined - total_removed
    return RetentionResult(
        examined=examined,
        kept=kept,
        oldest_kept=_iso(oldest) if oldest is not None else "none",
        removed=removed,
        cleared=cleared,
        table_order=order,
        counted=counted,
    )


def _make_temp_folder(temp_parent: str | None) -> tempfile.TemporaryDirectory:
    try:
        handle = tempfile.TemporaryDirectory(
            prefix="vacua-retention-", dir=temp_parent
        )
    except (OSError, ValueError):
        raise RetentionRefusal(REFUSE_TEMP) from None
    try:
        probe = Path(handle.name) / "write-probe"
        with open(probe, "wb") as stream:
            stream.write(b"ok")
            stream.flush()
            os.fsync(stream.fileno())
        probe.unlink()
    except OSError:
        handle.cleanup()
        raise RetentionRefusal(REFUSE_TEMP) from None
    return handle


def _copy_sqlite(source_path: Path, target_path: Path) -> None:
    source = sqlite3.connect(
        source_path.resolve().as_uri() + "?mode=ro", uri=True
    )
    target = sqlite3.connect(str(target_path))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def _seed_sample_store(now_dt: datetime) -> None:
    """Put sample rows in a fresh temp store with all rule boundaries."""
    store.ensure_table()

    def ago(days: int) -> str:
        return _iso(now_dt - timedelta(days=days))

    with store._connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "insert into waitlist"
                " (id, email, source, address, created_at, confirmed_at, verified, mail_status)"
                " values (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    1,
                    "rehearsal-active@example.com",
                    "landing",
                    "192.0.2.10",
                    ago(500),
                    ago(499),
                    1,
                    "",
                ),
            )
            cur.execute(
                "insert into waitlist"
                " (id, email, source, address, created_at, confirmed_at, verified, mail_status)"
                " values (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    2,
                    "rehearsal-removed@example.com",
                    "landing",
                    "",
                    ago(100),
                    None,
                    1,
                    "removed",
                ),
            )
            cur.execute(
                "insert into service_requests"
                " (id, name, email, repository, note, owner_note, address,"
                " handled_at, created_at, verified, mail_status, intake_state,"
                " intake_code, intake_attempted_at, audit_status, audit_updated_at,"
                " audit_run_url, audit_report_url, audit_reason,"
                " audit_report_mailed_at, audit_failure_notified_at,"
                " audit_started_at, audit_stuck_at, audit_stuck_notified_at,"
                " status_key_hash, status_link_mailed_at)"
                " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                " %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    1,
                    "Rehearsal Reader",
                    "old-request@example.com",
                    "https://example.org/example/rehearsal",
                    "Old note",
                    "Owner note",
                    "192.0.2.11",
                    None,
                    ago(401),
                    1,
                    "sent",
                    "sent",
                    "",
                    ago(401),
                    "ready",
                    ago(400),
                    "https://audit.example/runs/1",
                    "https://audit.example/reports/1",
                    "",
                    ago(400),
                    None,
                    ago(401),
                    None,
                    None,
                    "a" * 64,
                    ago(401),
                ),
            )
            cur.execute(
                "insert into service_requests"
                " (id, name, email, repository, note, owner_note, address,"
                " handled_at, created_at, verified, mail_status, intake_state,"
                " intake_code, intake_attempted_at, audit_status, audit_updated_at,"
                " audit_run_url, audit_report_url, audit_reason,"
                " audit_report_mailed_at, audit_failure_notified_at,"
                " audit_started_at, audit_stuck_at, audit_stuck_notified_at,"
                " status_key_hash, status_link_mailed_at)"
                " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
                " %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    2,
                    "Fresh Customer",
                    "fresh-request@example.com",
                    "https://example.org/example/fresh",
                    "Fresh note",
                    "",
                    "192.0.2.12",
                    None,
                    ago(1),
                    1,
                    "sent",
                    "sent",
                    "",
                    ago(1),
                    "not_started",
                    None,
                    "",
                    "",
                    "",
                    None,
                    None,
                    None,
                    None,
                    None,
                    "",
                    None,
                ),
            )
            cur.execute(
                "insert into confirmation_mails (email, sent_at) values (%s, %s)",
                ("old-mail@example.com", ago(201)),
            )
            cur.execute(
                "insert into confirmation_mails (email, sent_at) values (%s, %s)",
                ("fresh-mail@example.com", ago(1)),
            )
            cur.execute(
                "insert into request_mails (email, repository, sent_at)"
                " values (%s, %s, %s)",
                ("old-mail@example.com", "https://example.org/example/old", ago(201)),
            )
            cur.execute(
                "insert into request_mails (email, repository, sent_at)"
                " values (%s, %s, %s)",
                ("fresh-mail@example.com", "https://example.org/example/fresh", ago(1)),
            )
            cur.execute(
                "insert into signup_attempts (email, attempted_at) values (%s, %s)",
                ("old-attempt@example.com", ago(201)),
            )
            cur.execute(
                "insert into signup_attempts (email, attempted_at) values (%s, %s)",
                ("fresh-attempt@example.com", ago(1)),
            )
            cur.execute(
                "insert into request_attempts (email, attempted_at) values (%s, %s)",
                ("old-attempt@example.com", ago(201)),
            )
            cur.execute(
                "insert into request_attempts (email, attempted_at) values (%s, %s)",
                ("fresh-attempt@example.com", ago(1)),
            )
            cur.execute(
                "insert into address_attempts (scope, address, attempted_at)"
                " values (%s, %s, %s)",
                ("signup", "192.0.2.20", ago(201)),
            )
            cur.execute(
                "insert into address_attempts (scope, address, attempted_at)"
                " values (%s, %s, %s)",
                ("signup", "192.0.2.21", ago(1)),
            )
            cur.execute(
                "insert into form_refusals (id, form, refused_at) values (%s, %s, %s)",
                (1, "signup", ago(201)),
            )
            cur.execute(
                "insert into form_refusals (id, form, refused_at) values (%s, %s, %s)",
                (2, "request", ago(1)),
            )
            cur.execute(
                "insert into mail_sends (id, sent_at) values (%s, %s)",
                (1, ago(201)),
            )
            cur.execute(
                "insert into mail_sends (id, sent_at) values (%s, %s)",
                (2, ago(1)),
            )
            cur.execute(
                "insert into audit_runner_state"
                " (id, failure_count, outage_mailed_at, last_error, updated_at)"
                " values (%s, %s, %s, %s, %s)",
                (1, 0, None, "", ago(201)),
            )


def _run_on_temp(source, rules, now_dt, temp_parent) -> RetentionResult:
    handle = _make_temp_folder(temp_parent)
    try:
        folder = Path(handle.name)
        temp_db = folder / "store.db"
        copied = False
        dsn = _read_setting(source, "DATABASE_URL")
        if dsn.startswith("sqlite://"):
            target = dsn[len("sqlite://") :]
            while target.startswith("//"):
                target = target[1:]
            if target not in (":memory:", "/:memory:"):
                try:
                    real = _safe_path(target, "store")
                    info = real.lstat()
                    if (
                        stat.S_ISREG(info.st_mode)
                        and info.st_size > 0
                        and info.st_size <= backup_lib.MAX_STORE_BYTES
                    ):
                        with open(real, "rb") as stream:
                            header = stream.read(len(backup_lib.SQLITE_HEADER))
                        if header == backup_lib.SQLITE_HEADER:
                            _copy_sqlite(real, temp_db)
                            copied = True
                except Exception:
                    copied = False
        with _database("sqlite://" + str(temp_db)):
            if not copied:
                _seed_sample_store(now_dt)
            return _apply_rules(rules, now_dt)
    finally:
        handle.cleanup()


def run_rehearsal(
    env=None,
    out=print,
    now=None,
    temp_parent: str | None = None,
    github=None,
    rules_path=None,
    issue: bool = True,
) -> int:
    source = os.environ if env is None else env
    now_dt = utc_now() if now is None else now
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    else:
        now_dt = now_dt.astimezone(timezone.utc).replace(microsecond=0)
    client = github
    try:
        rules = load_rules(rules_path)
        result = _run_on_temp(source, rules, now_dt, temp_parent)
        line = summary_line(result)
        if issue and client is None:
            client = _github_client(source)
        if issue:
            _update_issue(client, "rehearsal", line, now_dt)
    except RetentionRefusal as error:
        if issue:
            try:
                if client is None:
                    client = _github_client(source)
                _update_issue(client, "rehearsal", error.line, now_dt)
            except Exception:
                pass
        out(error.line)
        return 1
    except Exception:
        out(REFUSE_FALLBACK)
        return 1
    out(line)
    return 0


def run_live(
    env=None,
    out=print,
    backup_dir=None,
    backup_file=None,
    now=None,
    temp_parent: str | None = None,
    github=None,
    rules_path=None,
    issue: bool = True,
) -> int:
    source = os.environ if env is None else env
    now_dt = utc_now() if now is None else now
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    else:
        now_dt = now_dt.astimezone(timezone.utc).replace(microsecond=0)
    client = github
    try:
        rules = load_rules(rules_path)
        dsn = _check_store_safe(source)
        if issue and client is None:
            client = _github_client(source)
        _require_today_backup(
            source,
            now_dt,
            backup_dir=backup_dir,
            backup_file=backup_file,
            github=client,
        )
        with _database(dsn):
            result = _apply_rules(rules, now_dt)
        line = summary_line(result)
        if issue:
            _update_issue(client, "live", line, now_dt)
    except RetentionRefusal as error:
        if issue:
            try:
                if client is None:
                    client = _github_client(source)
                _update_issue(client, "live", error.line, now_dt)
            except Exception:
                pass
        out(error.line)
        return 1
    except Exception:
        out(REFUSE_FALLBACK)
        return 1
    out(line)
    return 0


def _tombstone_hash(target_text: str) -> str:
    return hashlib.sha256(target_text.encode("utf-8")).hexdigest()


def _normalize_email(value) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def _tombstone_present(cur, target_hash: str) -> dict | None:
    if store._is_sqlite():
        cur.execute(
            "select 1 from sqlite_master"
            " where type = 'table' and name = 'retention_tombstones'"
        )
    else:
        cur.execute(
            "select 1 from information_schema.tables"
            " where table_schema = current_schema()"
            " and table_name = 'retention_tombstones'"
        )
    if cur.fetchone() is None:
        return None
    cur.execute(
        "select rows_removed, table_counts from retention_tombstones"
        " where target_hash = %s",
        (target_hash,),
    )
    row = cur.fetchone()
    if not row:
        return None
    try:
        counts = json.loads(row[1]) if isinstance(row[1], str) else {}
    except Exception:
        counts = {}
    if not isinstance(counts, dict):
        counts = {}
    clean = {}
    for table in ERASE_TABLES:
        value = counts.get(table, 0)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            clean[table] = value
    return {"rows_removed": int(row[0] or 0), "counts": clean}


def _ensure_tombstone_table(cur) -> None:
    cur.execute(
        "create table if not exists retention_tombstones ("
        "target_hash text primary key, "
        "erased_at text not null, "
        "rows_removed integer not null, "
        "table_counts text not null)"
    )


def erase_lines(counts: dict[str, int], rows_removed: int) -> list[str]:
    tables = [table for table in ERASE_TABLES if counts.get(table, 0) > 0]
    table_word = "table" if len(tables) == 1 else "tables"
    lines = [
        "Erased 1 customer: %d rows removed from %d %s; tombstone kept."
        % (rows_removed, len(tables), table_word)
    ]
    for table in tables:
        lines.append("%s: %d removed" % (table, counts[table]))
    lines.append("retention_tombstones: 1 kept")
    return lines


def _distinct_customer_names(cur, email: str) -> set[str]:
    cur.execute(
        "select name from service_requests where lower(trim(email)) = %s",
        (email,),
    )
    names = set()
    for (raw_name,) in cur.fetchall():
        if not isinstance(raw_name, str):
            continue
        name = " ".join(raw_name.split()).casefold()
        if not name or raw_name.strip() == REMOVED_NAME:
            continue
        names.add(name)
    return names


def _delete_email_rows(cur, email: str) -> dict[str, int]:
    counts = {}
    for table in ERASE_TABLES:
        cur.execute(
            "delete from %s where lower(trim(email)) = %%s" % table,
            (email,),
        )
        count = cur.rowcount
        if isinstance(count, int) and count > 0:
            counts[table] = count
    return counts


def _delete_request_id(cur, request_id: int) -> dict[str, int]:
    cur.execute("delete from service_requests where id = %s", (request_id,))
    count = cur.rowcount
    return {"service_requests": count} if isinstance(count, int) and count > 0 else {}


def run_erase(
    target,
    env=None,
    out=print,
    backup_dir=None,
    backup_file=None,
    now=None,
    github=None,
    issue: bool = False,
) -> int:
    source = os.environ if env is None else env
    now_dt = utc_now() if now is None else now
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    else:
        now_dt = now_dt.astimezone(timezone.utc).replace(microsecond=0)
    try:
        text = target.strip() if isinstance(target, str) else ""
        if not text:
            raise RetentionRefusal(REFUSE_NO_MATCH)
        is_id = text.isdigit()
        if is_id:
            target_hash = _tombstone_hash("id:%d" % int(text))
        else:
            email_target = _normalize_email(text)
            if not email_target:
                raise RetentionRefusal(REFUSE_NO_MATCH)
            target_hash = _tombstone_hash("email:" + email_target)
        dsn = _check_store_safe(source)
        _require_today_backup(
            source,
            now_dt,
            backup_dir=backup_dir,
            backup_file=backup_file,
            github=github,
        )
        with _database(dsn):
            with store._connect() as conn:
                with conn.cursor() as cur:
                    existing = _tombstone_present(cur, target_hash)
                    counts: dict[str, int] = {}
                    if is_id:
                        request_id = int(text)
                        cur.execute(
                            "select email, name from service_requests where id = %s",
                            (request_id,),
                        )
                        row = cur.fetchone()
                        if row is None:
                            if existing is not None:
                                for line in erase_lines(
                                    existing["counts"], existing["rows_removed"]
                                ):
                                    out(line)
                                return 0
                            raise RetentionRefusal(REFUSE_NO_MATCH)
                        raw_email = _normalize_email(row[0])
                        if (
                            raw_email
                            and raw_email != REMOVED_EMAIL
                            and len(_distinct_customer_names(cur, raw_email)) > 1
                        ):
                            raise RetentionRefusal(REFUSE_AMBIGUOUS)
                        if raw_email and raw_email != REMOVED_EMAIL:
                            counts = _delete_email_rows(cur, raw_email)
                        else:
                            counts = _delete_request_id(cur, request_id)
                    else:
                        email_target = _normalize_email(text)
                        if len(_distinct_customer_names(cur, email_target)) > 1:
                            raise RetentionRefusal(REFUSE_AMBIGUOUS)
                        counts = _delete_email_rows(cur, email_target)
                        if not counts:
                            if existing is not None:
                                for line in erase_lines(
                                    existing["counts"], existing["rows_removed"]
                                ):
                                    out(line)
                                return 0
                            raise RetentionRefusal(REFUSE_NO_MATCH)
                    total = sum(counts.values())
                    _ensure_tombstone_table(cur)
                    counts_text = json.dumps(counts, sort_keys=True)
                    if existing is None:
                        cur.execute(
                            "insert into retention_tombstones"
                            " (target_hash, erased_at, rows_removed, table_counts)"
                            " values (%s, %s, %s, %s)",
                            (target_hash, _iso(now_dt), total, counts_text),
                        )
                    else:
                        cur.execute(
                            "update retention_tombstones set erased_at = %s,"
                            " rows_removed = %s, table_counts = %s"
                            " where target_hash = %s",
                            (_iso(now_dt), total, counts_text, target_hash),
                        )
            lines = erase_lines(counts, total)
            if issue:
                client = github
                if client is None:
                    client = _github_client(source)
                _update_issue(client, "erase", lines[0], now_dt)
    except RetentionRefusal as error:
        out(error.line)
        return 1
    except Exception:
        out(REFUSE_FALLBACK)
        return 1
    for line in lines:
        out(line)
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    parser = PlainArgumentParser(
        description="Age out old store rows and erase one customer on request."
    )
    parser.add_argument("--rehearsal", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--erase", default=None)
    parser.add_argument("--rules", default=None)
    parser.add_argument("--backup-dir", default=None)
    parser.add_argument("--backup-file", default=None)
    parser.add_argument("--temp-dir", default=None)
    try:
        args = parser.parse_args(sys.argv[1:] if argv is None else list(argv))
    except BadArguments:
        out("Error: bad arguments.")
        return 1
    modes = int(args.rehearsal) + int(args.live) + int(args.erase is not None)
    if modes != 1:
        out("Error: choose --rehearsal, --live or --erase.")
        return 1
    try:
        if args.rehearsal:
            return run_rehearsal(
                out=out,
                now=None,
                temp_parent=args.temp_dir,
                rules_path=args.rules,
            )
        if args.live:
            return run_live(
                out=out,
                backup_dir=args.backup_dir,
                backup_file=args.backup_file,
                temp_parent=args.temp_dir,
                rules_path=args.rules,
            )
        return run_erase(
            args.erase,
            out=out,
            backup_dir=args.backup_dir,
            backup_file=args.backup_file,
        )
    except RetentionRefusal as error:
        out(error.line)
        return 1
    except Exception:
        out(REFUSE_FALLBACK)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
