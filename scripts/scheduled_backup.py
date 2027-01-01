#!/usr/bin/env python3
"""Back up the live store from the owner export over HTTPS only.

The script reads `/owner` and `/owner/export` from the site named by
`VACUA_BASE_URL`, using the owner token from `VACUA_OWNER_TOKEN` in the
Authorization header. It checks the page counts against the export counts,
checks the export format and checksum with the existing backup library, and
writes one dated encrypted backup file into the folder named by `BACKUP_DIR`
or `--out-dir`. The backup is encrypted with `VACUA_BACKUP_KEY` before it
touches the disk; the plain export is never written as a file. The key is
never printed, logged or stored in the backup file.

On failure it writes no file and prints one plain `FAIL:` line. When GitHub
issue settings are present it opens or updates one issue titled
`Scheduled store backup failed`. A later good run closes that issue with a
one-line note. It never prints the token or stored customer data.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(SCRIPTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import backup_crypto
import restore_store
import store_backup_lib as backup_lib
from launch_files import BadArguments, PlainArgumentParser
from store_backup_lib import BackupFormatError

ISSUE_TITLE = "Scheduled store backup failed"
ASSIGNEE = "KingVacua"
MARKER = "scheduled-store-backup"
MAX_URL_LENGTH = 2048
MAX_TOKEN_LENGTH = 4096
MAX_OUT_DIR_LENGTH = 4096
MAX_PAGE_BYTES = 1_000_000
MAX_EXPORT_BYTES = backup_lib.MAX_BACKUP_BYTES + 1_000_000
MAX_GITHUB_BYTES = 1_000_000
TIMEOUT_SECONDS = 30
GITHUB_TIMEOUT_SECONDS = 20
REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class ConfigError(RuntimeError):
    """A backup setting is missing or not valid."""


class BackupFailure(RuntimeError):
    """A plain backup failure safe to print without stored data."""


class IssueError(RuntimeError):
    """A plain GitHub issue call failure."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _read_text_setting(source, name: str, limit: int) -> str:
    try:
        value = source.get(name, "")
    except Exception:
        raise ConfigError("%s could not be read" % name) from None
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ConfigError("%s has a bad type" % name)
    if len(value) > limit:
        raise ConfigError("%s is too large" % name)
    return value.strip()


def read_base_url(source) -> str:
    value = _read_text_setting(source, "VACUA_BASE_URL", MAX_URL_LENGTH)
    if not value:
        raise ConfigError("VACUA_BASE_URL is not set")
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in value):
        raise ConfigError("VACUA_BASE_URL is not valid")
    try:
        parts = urlsplit(value)
        parts.port
        host = parts.hostname
    except ValueError:
        raise ConfigError("VACUA_BASE_URL is not valid") from None
    if parts.scheme != "https" or not host:
        raise ConfigError("VACUA_BASE_URL must start with https://")
    if parts.username is not None or parts.password is not None:
        raise ConfigError("VACUA_BASE_URL is not valid")
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        raise ConfigError("VACUA_BASE_URL is not valid")
    return "https://" + parts.netloc


def read_owner_token(source) -> str:
    value = _read_text_setting(source, "VACUA_OWNER_TOKEN", MAX_TOKEN_LENGTH)
    if not value:
        raise ConfigError("VACUA_OWNER_TOKEN is not set")
    if (
        len(value) < 32
        or not value.isascii()
        or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value)
    ):
        raise ConfigError("VACUA_OWNER_TOKEN is not valid")
    return value


def read_backup_key(source) -> bytes:
    try:
        return backup_crypto.key_from_setting(source)
    except backup_crypto.BackupCryptoError as error:
        raise ConfigError(str(error)) from None


def read_out_dir(value: str | None) -> str:
    if value is None:
        raise ConfigError("backup folder is not set")
    if not isinstance(value, str):
        raise ConfigError("backup folder is not valid")
    text = value.strip()
    if not text or len(text) > MAX_OUT_DIR_LENGTH:
        raise ConfigError("backup folder is not set")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ConfigError("backup folder is not valid")
    raw = Path(text).expanduser()
    refusal = backup_lib.unsafe_path_reason(str(raw), "backup folder")
    if refusal:
        raise ConfigError("backup folder is not valid")
    return text


def _fetch_https(
    base_url: str,
    path: str,
    token: str,
    limit: int,
    timeout: float = TIMEOUT_SECONDS,
    context=None,
    authorization: bool = True,
) -> bytes:
    parts = urlsplit(base_url)
    host = parts.hostname
    port = parts.port or 443
    connection = None
    try:
        connection = http.client.HTTPSConnection(
            host, port=port, timeout=timeout, context=context
        )
        headers = {
            "Accept": "text/html,application/json,*/*",
            "User-Agent": "vacua-scheduled-backup/1",
            "Connection": "close",
        }
        if authorization:
            headers["Authorization"] = "Bearer " + token
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        status = getattr(response, "status", None)
        if isinstance(status, bool) or not isinstance(status, int):
            raise BackupFailure("site did not answer")
        body = response.read(limit + 1)
        challenge_header = response.getheader("cf-mitigated", "")
    except BackupFailure:
        raise
    except TimeoutError:
        raise BackupFailure("site did not answer (timed out)") from None
    except (
        OSError,
        ValueError,
        http.client.HTTPException,
    ):
        raise BackupFailure("site did not answer") from None
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
    raw = bytes(body) if isinstance(body, (bytes, bytearray)) else b""
    if (
        status == 429
        and str(challenge_header).strip().lower() == "challenge"
    ):
        raise BackupFailure("site answered a Cloudflare challenge page (HTTP 429)")
    if status == 503 and b"under construction" in raw.lower():
        raise BackupFailure("site is under construction (HTTP 503)")
    if status in (401, 403, 404, 429):
        raise BackupFailure("owner login or permission was refused")
    if status != 200:
        raise BackupFailure("site did not answer (HTTP %d)" % status)
    if not isinstance(body, (bytes, bytearray)):
        raise BackupFailure("export is incomplete")
    raw = bytes(body)
    if len(raw) > limit:
        raise BackupFailure("export is incomplete")
    return raw


def _page_counts(raw: bytes) -> tuple[int, int]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise BackupFailure("export is incomplete") from None
    waitlist = re.search(r"Waitlist signups \((\d+)\)", text)
    requests = re.search(r"Service requests \((\d+)\)", text)
    if not waitlist or not requests:
        raise BackupFailure("export is incomplete")
    return int(waitlist.group(1)), int(requests.group(1))


def _verify_document(raw: str, expected: tuple[int, int] | None = None) -> dict:
    try:
        document = restore_store.parse_document(raw, verify_checksum=False)
    except BackupFormatError as error:
        if "checksum" in str(error):
            raise BackupFailure("backup checksum does not match") from None
        raise BackupFailure("export is incomplete") from None
    try:
        backup_lib.verify_checksum(document)
    except BackupFormatError:
        raise BackupFailure("backup checksum does not match") from None
    tables = document["tables"]
    if expected is not None:
        if (
            len(tables.get("waitlist", [])) != expected[0]
            or len(tables.get("service_requests", [])) != expected[1]
        ):
            raise BackupFailure("export is incomplete")
    return document


def _write_backup(
    out_dir: str,
    date_text: str,
    document: dict,
    expected: tuple[int, int],
    key: bytes,
) -> Path:
    base = Path(out_dir).expanduser()
    temp_path = None
    try:
        if base.exists() and (base.is_symlink() or not base.is_dir()):
            raise BackupFailure("backup file could not be written")
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        if base.is_symlink() or not base.is_dir():
            raise BackupFailure("backup file could not be written")
        target = base / ("vacua-store-backup-%s.json.enc" % date_text)
        try:
            info = target.lstat()
        except FileNotFoundError:
            info = None
        if info is not None and not stat.S_ISREG(info.st_mode):
            raise BackupFailure("backup file could not be written")
        plaintext = (
            json.dumps(document, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")
        try:
            encrypted = backup_crypto.encrypt_bytes(plaintext, key)
        except backup_crypto.BackupCryptoError:
            raise BackupFailure("backup could not be encrypted") from None
        descriptor, temp_name = tempfile.mkstemp(
            dir=str(base), prefix=".store-backup-", suffix=".tmp"
        )
        temp_path = Path(temp_name)
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encrypted)
            handle.flush()
            os.fsync(handle.fileno())
        written = temp_path.read_bytes()
        try:
            unlocked = backup_crypto.decrypt_bytes(written, key)
            _verify_document(unlocked.decode("utf-8"), expected)
        except (backup_crypto.BackupCryptoError, UnicodeDecodeError):
            raise BackupFailure("backup could not be encrypted") from None
        os.replace(temp_path, target)
        temp_path = None
        return target
    except BackupFailure:
        raise
    except Exception:
        raise BackupFailure("backup file could not be written") from None
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass


def _valid_api_url(value: str) -> bool:
    if not value or len(value) > MAX_URL_LENGTH:
        return False
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in value):
        return False
    try:
        parts = urlsplit(value)
        parts.port
        host = parts.hostname
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        return False
    return True


class GitHubIssues:
    """Small standard-library GitHub issue client that never prints secrets."""

    def __init__(self, repository: str, token: str, api_url: str):
        self.repository = repository
        self.token = token
        self.api_url = api_url.rstrip("/")

    def _request(self, method: str, path: str, payload=None):
        data = None
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + self.token,
            "User-Agent": "vacua-scheduled-backup/1",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            request = urllib.request.Request(
                self.api_url + path, data=data, headers=headers, method=method
            )
            with urllib.request.urlopen(
                request, timeout=GITHUB_TIMEOUT_SECONDS
            ) as answer:
                status = getattr(answer, "status", 200)
                if isinstance(status, bool) or not isinstance(status, int):
                    raise IssueError("GitHub issue call gave a bad answer")
                if status < 200 or status >= 300:
                    raise IssueError("GitHub issue call answered HTTP %s" % status)
                raw = answer.read(MAX_GITHUB_BYTES + 1)
        except IssueError:
            raise
        except urllib.error.HTTPError as error:
            code = getattr(error, "code", None)
            if isinstance(code, bool) or not isinstance(code, int):
                raise IssueError("GitHub issue call gave a bad answer") from None
            raise IssueError("GitHub issue call answered HTTP %s" % code) from None
        except urllib.error.URLError as error:
            reason = getattr(error, "reason", error)
            if isinstance(reason, TimeoutError):
                raise IssueError("GitHub issue call timed out") from None
            raise IssueError("GitHub issue call did not answer") from None
        except TimeoutError:
            raise IssueError("GitHub issue call timed out") from None
        except (OSError, http.client.HTTPException, ValueError):
            raise IssueError("GitHub issue call did not answer") from None
        if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_GITHUB_BYTES:
            raise IssueError("GitHub issue call gave a bad answer")
        try:
            text = bytes(raw).decode("utf-8")
        except UnicodeDecodeError:
            raise IssueError("GitHub issue call gave a bad answer") from None
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except (TypeError, ValueError):
            raise IssueError("GitHub issue call gave a bad answer") from None

    def open_issues(self, title: str) -> list[dict]:
        items = self._request(
            "GET",
            "/repos/%s/issues?state=open&per_page=100" % self.repository,
        )
        if not isinstance(items, list):
            raise IssueError("GitHub issue call answered a bad issue list")
        found = []
        for item in items:
            if not isinstance(item, dict) or "pull_request" in item:
                continue
            if str(item.get("title", "")) != title:
                continue
            number = item.get("number")
            if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
                raise IssueError("GitHub issue call answered a bad issue number")
            found.append(item)
        found.sort(key=lambda item: item["number"])
        return found

    def create_issue(self, title: str, body: str) -> int:
        created = self._request(
            "POST",
            "/repos/%s/issues" % self.repository,
            {"title": title, "body": body, "assignees": [ASSIGNEE]},
        )
        if not isinstance(created, dict):
            raise IssueError("GitHub issue call answered without a number")
        number = created.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
            raise IssueError("GitHub issue call answered without a number")
        return number

    def comment_issue(self, number: int, body: str) -> None:
        comment = self._request(
            "POST",
            "/repos/%s/issues/%s/comments" % (self.repository, number),
            {"body": body},
        )
        if not isinstance(comment, dict):
            raise IssueError("GitHub issue comment gave a bad answer")
        comment_id = comment.get("id")
        if (
            isinstance(comment_id, bool)
            or not isinstance(comment_id, int)
            or comment_id <= 0
        ):
            raise IssueError("GitHub issue comment gave a bad answer")

    def close_issue(self, number: int, note: str) -> None:
        self.comment_issue(number, note)
        closed = self._request(
            "PATCH",
            "/repos/%s/issues/%s" % (self.repository, number),
            {"state": "closed"},
        )
        if not isinstance(closed, dict) or closed.get("state") != "closed":
            raise IssueError("GitHub issue close gave a bad answer")


def issue_client(source) -> GitHubIssues | None:
    repository = _read_text_setting(
        source, "GITHUB_REPOSITORY", 200
    )
    gh_token = _read_text_setting(source, "GH_TOKEN", MAX_TOKEN_LENGTH)
    github_token = _read_text_setting(source, "GITHUB_TOKEN", MAX_TOKEN_LENGTH)
    token = gh_token or github_token
    if not repository and not token:
        return None
    if not REPOSITORY_RE.fullmatch(repository or ""):
        raise IssueError("GitHub issue settings are not valid")
    if (
        not token
        or not token.isascii()
        or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in token)
    ):
        raise IssueError("GitHub issue settings are not valid")
    api_url = _read_text_setting(source, "GITHUB_API_URL", MAX_URL_LENGTH)
    api_url = api_url or "https://api.github.com"
    if not _valid_api_url(api_url):
        raise IssueError("GitHub issue settings are not valid")
    return GitHubIssues(repository, token, api_url)


def failure_body(reason: str, time_text: str, base_url: str) -> str:
    return "\n".join(
        (
            "<!-- %s -->" % MARKER,
            "Scheduled store backup failed.",
            "",
            "Time: %s" % time_text,
            "Address: %s/owner/export" % base_url.rstrip("/"),
            "Reason: %s." % reason,
            "",
        )
    )


def _record_failure(source, reason: str, time_text: str, base_url: str) -> str:
    try:
        client = issue_client(source)
    except IssueError as error:
        return " %s." % error
    if client is None:
        return " No GitHub issue settings were set."
    try:
        item = None
        existing = client.open_issues(ISSUE_TITLE)
        if existing:
            item = existing[0]
            number = item["number"]
            client.comment_issue(
                number,
                "Scheduled store backup failed again at %s. Reason: %s."
                % (time_text, reason),
            )
            return " Commented on issue #%d." % number
        number = client.create_issue(
            ISSUE_TITLE, failure_body(reason, time_text, base_url)
        )
        return " Opened issue #%d." % number
    except IssueError as error:
        return " %s." % error


def _close_issue_on_success(
    source, time_text: str, row_count: int
) -> tuple[bool, str]:
    try:
        client = issue_client(source)
    except IssueError as error:
        return False, "FAIL: %s." % error
    if client is None:
        return True, " No GitHub issue settings were set."
    fragment = ""
    try:
        for item in client.open_issues(ISSUE_TITLE):
            number = item["number"]
            client.close_issue(
                number,
                "Scheduled store backup passed at %s with %d %s. Closing this issue."
                % (time_text, row_count, "row" if row_count == 1 else "rows"),
            )
            fragment += " Closed issue #%d." % number
    except IssueError as error:
        return False, "FAIL: %s." % error
    return True, fragment


def run(
    env=None,
    out_dir: str | None = None,
    out=print,
    now=None,
    timeout: float = TIMEOUT_SECONDS,
    ssl_context=None,
) -> int:
    source = os.environ if env is None else env
    current = _utc_now() if now is None else now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    else:
        current = current.astimezone(timezone.utc)
    date_text = current.strftime("%Y-%m-%d")
    time_text = current.strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        base_url = read_base_url(source)
        token = read_owner_token(source)
        folder = read_out_dir(
            out_dir if out_dir is not None else source.get("BACKUP_DIR", "")
        )
        key = read_backup_key(source)
    except ConfigError as error:
        out("Error: %s. No backup was made." % error)
        return 1
    try:
        page_raw = _fetch_https(
            base_url,
            "/owner?token=" + quote(token, safe=""),
            token,
            MAX_PAGE_BYTES,
            timeout=timeout,
            context=ssl_context,
            authorization=False,
        )
        expected = _page_counts(page_raw)
        export_raw = _fetch_https(
            base_url,
            "/owner/export",
            token,
            MAX_EXPORT_BYTES,
            timeout=timeout,
            context=ssl_context,
        )
        try:
            raw_text = export_raw.decode("utf-8")
        except UnicodeDecodeError:
            raise BackupFailure("export is incomplete") from None
        document = _verify_document(raw_text, expected)
        target = _write_backup(folder, date_text, document, expected, key)
    except BackupFailure as error:
        fragment = _record_failure(source, str(error), time_text, base_url)
        out("FAIL: %s.%s" % (error, fragment))
        return 1
    except Exception:
        fragment = _record_failure(source, "backup failed", time_text, base_url)
        out("FAIL: backup failed.%s" % fragment)
        return 1
    total = sum(len(rows) for rows in document["tables"].values())
    row_word = "row" if total == 1 else "rows"
    table_word = "table" if len(document["tables"]) == 1 else "tables"
    ok, fragment = _close_issue_on_success(source, time_text, total)
    if not ok:
        out(fragment)
        return 1
    out(
        "Backed up %d %s from %d %s to %s.%s"
        % (total, row_word, len(document["tables"]), table_word, target.name, fragment)
    )
    return 0


def main(argv: list[str] | None = None, out=print) -> int:
    parser = PlainArgumentParser(
        description="Back up the live store from the owner export over HTTPS only."
    )
    parser.add_argument(
        "--out-dir",
        default=None,
        help="folder for the dated backup; default comes from BACKUP_DIR",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=TIMEOUT_SECONDS,
        help="seconds to wait for one site answer (default: 30)",
    )
    arguments = sys.argv[1:] if argv is None else list(argv)
    try:
        args = parser.parse_args(arguments)
    except BadArguments:
        out("Error: bad arguments.")
        return 1
    if args.timeout <= 0 or args.timeout > 300:
        out("Error: timeout must be a number of seconds above 0 and up to 300. No backup was made.")
        return 1
    try:
        return run(out_dir=args.out_dir, out=out, timeout=args.timeout)
    except Exception:
        out("Error: scheduled backup failed.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
