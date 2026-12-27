#!/usr/bin/env python3
"""Encrypt and decrypt store backups with one shared backup key.

The key is 32 random bytes, written as 43 URL-safe base64 characters. It is
never written to a backup file, printed or committed. Use it from the
VACUA_BACKUP_KEY setting or from a private key file.

Encrypted files are small JSON envelopes. The backup itself is encrypted with
AES-256-GCM, so a wrong key or a changed byte is refused before any data is
used.

Usage:
  python scripts/backup_crypto.py keygen --out backup-key.txt
  python scripts/backup_crypto.py encrypt backup.json backup.json.enc
  python scripts/backup_crypto.py decrypt backup.json.enc backup.json
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
for _path in (str(SCRIPTS), str(ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except Exception:  # the library is checked before any encrypt or decrypt call
    InvalidTag = None
    AESGCM = None

FORMAT = "vacua-backup-encrypted"
VERSION = 1
ALGORITHM = "AES-256-GCM"
AAD = b"vacua-backup-encrypted:1"
KEY_BYTES = 32
KEY_TEXT_LENGTH = 43
KEY_TEXT_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
NONCE_BYTES = 12
TAG_BYTES = 16
MAX_KEY_FILE_BYTES = 4096
MAX_PLAINTEXT_BYTES = 10 * 1024 * 1024
MAX_ENCRYPTED_BYTES = 20 * 1024 * 1024
MAX_PATH_LENGTH = 4096
ENVELOPE_KEYS = frozenset({"format", "version", "algorithm", "nonce", "ciphertext"})
B64_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class BackupCryptoError(Exception):
    """A plain key or encryption error that is safe to print."""


def _require_library() -> None:
    if AESGCM is None or InvalidTag is None:
        raise BackupCryptoError("the backup encryption library is not installed")


def generate_key_text() -> str:
    """Return one new random backup key as 43 URL-safe base64 characters."""
    return base64.urlsafe_b64encode(os.urandom(KEY_BYTES)).decode("ascii").rstrip("=")


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _decode(text, label: str) -> bytes:
    if not isinstance(text, str) or not text or not B64_RE.fullmatch(text):
        raise BackupCryptoError("the %s is not valid" % label)
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError):
        raise BackupCryptoError("the %s is not valid" % label) from None


def key_bytes_from_text(text) -> bytes:
    """Check one key text and return its 32 key bytes."""
    if not isinstance(text, str):
        raise BackupCryptoError("the backup key is not valid")
    value = text.strip()
    if len(value) != KEY_TEXT_LENGTH or not KEY_TEXT_RE.fullmatch(value):
        raise BackupCryptoError("the backup key is not valid")
    raw = _decode(value, "backup key")
    if len(raw) != KEY_BYTES:
        raise BackupCryptoError("the backup key is not valid")
    return raw


def key_from_setting(source, name: str = "VACUA_BACKUP_KEY") -> bytes:
    """Read and check a backup key from one settings mapping."""
    try:
        value = source.get(name, "")
    except Exception:
        raise BackupCryptoError("%s could not be read" % name) from None
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise BackupCryptoError("%s is not valid" % name)
    text = value.strip()
    if not text:
        raise BackupCryptoError("%s is not set" % name)
    try:
        return key_bytes_from_text(text)
    except BackupCryptoError:
        raise BackupCryptoError("%s is not valid" % name) from None


def encrypt_bytes(plaintext: bytes, key: bytes) -> bytes:
    """Return one encrypted JSON envelope for the plaintext bytes."""
    _require_library()
    if not isinstance(plaintext, (bytes, bytearray)):
        raise BackupCryptoError("the backup data is not valid")
    if not isinstance(key, (bytes, bytearray)) or len(key) != KEY_BYTES:
        raise BackupCryptoError("the backup key is not valid")
    if len(plaintext) > MAX_PLAINTEXT_BYTES:
        raise BackupCryptoError("the backup file is too large")
    nonce = os.urandom(NONCE_BYTES)
    try:
        ciphertext = AESGCM(bytes(key)).encrypt(nonce, bytes(plaintext), AAD)
    except Exception:
        raise BackupCryptoError("the backup could not be encrypted") from None
    envelope = {
        "format": FORMAT,
        "version": VERSION,
        "algorithm": ALGORITHM,
        "nonce": _encode(nonce),
        "ciphertext": _encode(ciphertext),
    }
    raw = (
        json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode("utf-8")
    if len(raw) > MAX_ENCRYPTED_BYTES:
        raise BackupCryptoError("the encrypted backup is too large")
    return raw


def is_encrypted_bytes(data: bytes) -> bool:
    """Return True when the bytes look like one encrypted backup envelope."""
    if not isinstance(data, (bytes, bytearray)):
        return False
    if len(data) == 0 or len(data) > MAX_ENCRYPTED_BYTES:
        return False
    try:
        text = bytes(data).decode("utf-8")
        document = json.loads(text)
    except (UnicodeDecodeError, TypeError, ValueError):
        return False
    return isinstance(document, dict) and document.get("format") == FORMAT


def decrypt_bytes(data: bytes, key: bytes) -> bytes:
    """Return the plaintext bytes for one encrypted backup envelope."""
    _require_library()
    if not isinstance(data, (bytes, bytearray)):
        raise BackupCryptoError("the encrypted backup is not valid")
    raw = bytes(data)
    if len(raw) == 0:
        raise BackupCryptoError("the encrypted backup is empty")
    if len(raw) > MAX_ENCRYPTED_BYTES:
        raise BackupCryptoError("the encrypted backup is too large")
    if not isinstance(key, (bytes, bytearray)) or len(key) != KEY_BYTES:
        raise BackupCryptoError("the backup key is not valid")
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise BackupCryptoError("the encrypted backup is not valid") from None
    if (
        not isinstance(document, dict)
        or set(document) != ENVELOPE_KEYS
        or document.get("format") != FORMAT
        or isinstance(document.get("version"), bool)
        or document.get("version") != VERSION
        or document.get("algorithm") != ALGORITHM
    ):
        raise BackupCryptoError("the encrypted backup is not valid")
    nonce = _decode(document.get("nonce"), "backup nonce")
    ciphertext = _decode(document.get("ciphertext"), "backup data")
    if len(nonce) != NONCE_BYTES:
        raise BackupCryptoError("the encrypted backup is not valid")
    if len(ciphertext) < TAG_BYTES or len(ciphertext) > MAX_ENCRYPTED_BYTES:
        raise BackupCryptoError("the encrypted backup is not valid")
    try:
        return AESGCM(bytes(key)).decrypt(nonce, ciphertext, AAD)
    except InvalidTag:
        raise BackupCryptoError(
            "the backup key is wrong or the file was changed"
        ) from None
    except Exception:
        raise BackupCryptoError("the encrypted backup could not be unlocked") from None


def _safe_path(path_text, label: str) -> Path:
    if isinstance(path_text, Path):
        path_text = str(path_text)
    if not isinstance(path_text, str):
        raise BackupCryptoError("the %s path is not valid" % label)
    text = path_text.strip()
    if not text or len(text) > MAX_PATH_LENGTH:
        raise BackupCryptoError("the %s path is not valid" % label)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise BackupCryptoError("the %s path is not valid" % label)
    raw = Path(text).expanduser()
    if any(part == ".." for part in raw.parts):
        raise BackupCryptoError("the %s path is not allowed" % label)
    try:
        absolute = Path(os.path.abspath(str(raw)))
    except OSError:
        raise BackupCryptoError("the %s path is not valid" % label) from None
    for part in (absolute, *absolute.parents):
        try:
            if part.is_symlink():
                raise BackupCryptoError("the %s path is a symlink" % label)
        except OSError:
            raise BackupCryptoError("the %s path is not valid" % label) from None
    return absolute


def read_private_file(path_text, label: str, limit: int) -> bytes:
    """Read one regular private file with a size limit."""
    target = _safe_path(path_text, label)
    try:
        info = target.lstat()
    except FileNotFoundError:
        raise BackupCryptoError("the %s file is missing" % label) from None
    except OSError:
        raise BackupCryptoError("the %s file could not be read" % label) from None
    if not stat.S_ISREG(info.st_mode):
        raise BackupCryptoError("the %s file is not a regular file" % label)
    if info.st_size <= 0 or info.st_size > limit:
        raise BackupCryptoError("the %s file is empty or too large" % label)
    try:
        with open(target, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        raise BackupCryptoError("the %s file could not be read" % label) from None
    if len(data) > limit:
        raise BackupCryptoError("the %s file is empty or too large" % label)
    return data


def read_key_file(path_text) -> bytes:
    """Read and check one backup key file."""
    raw = read_private_file(path_text, "key", MAX_KEY_FILE_BYTES)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise BackupCryptoError("the backup key is not valid") from None
    return key_bytes_from_text(text)


def write_private_file(path_text, data: bytes, overwrite: bool = False) -> Path:
    """Write bytes to one private file atomically, mode 0600."""
    if not isinstance(data, (bytes, bytearray)):
        raise BackupCryptoError("the output data is not valid")
    target = _safe_path(path_text, "output")
    try:
        info = target.lstat()
    except FileNotFoundError:
        info = None
    except OSError:
        raise BackupCryptoError("the output path could not be used") from None
    if info is not None:
        if not stat.S_ISREG(info.st_mode):
            raise BackupCryptoError("the output path is not a regular file")
        if not overwrite:
            raise BackupCryptoError(
                "the output file already exists; pass --overwrite to replace it"
            )
    temp_path = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor, temp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=".backup-crypto-", suffix=".tmp"
        )
        temp_path = Path(temp_name)
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(bytes(data))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
        temp_path = None
        return target
    except BackupCryptoError:
        raise
    except Exception:
        raise BackupCryptoError("the output file could not be written") from None
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass


def _key_for_args(key_file) -> bytes:
    if key_file is not None:
        return read_key_file(key_file)
    return key_from_setting(os.environ)


def _command_keygen(args: list[str], out) -> int:
    out_path = None
    index = 0
    while index < len(args):
        token = args[index]
        if token == "--out" and index + 1 < len(args) and out_path is None:
            out_path = args[index + 1]
            index += 2
            continue
        out("Error: usage: backup_crypto.py keygen --out FILE")
        return 1
    if out_path is None:
        out("Error: usage: backup_crypto.py keygen --out FILE")
        return 1
    try:
        key_text = generate_key_text()
        target = write_private_file(out_path, (key_text + "\n").encode("utf-8"))
    except BackupCryptoError as error:
        out("Error: %s." % error)
        return 1
    out("Wrote a new backup key to %s." % target)
    return 0


def _command_crypt(command: str, args: list[str], out) -> int:
    positional = []
    key_file = None
    overwrite = False
    index = 0
    while index < len(args):
        token = args[index]
        if token == "--key-file":
            if index + 1 >= len(args) or key_file is not None:
                out("Error: bad arguments.")
                return 1
            key_file = args[index + 1]
            index += 2
            continue
        if token == "--overwrite" and not overwrite:
            overwrite = True
            index += 1
            continue
        if token.startswith("-"):
            out("Error: bad arguments.")
            return 1
        positional.append(token)
        index += 1
    if len(positional) != 2:
        out("Error: bad arguments.")
        return 1
    source, target = positional
    try:
        key = _key_for_args(key_file)
        if command == "encrypt":
            plaintext = read_private_file(source, "backup", MAX_PLAINTEXT_BYTES)
            data = encrypt_bytes(plaintext, key)
            write_private_file(target, data, overwrite=overwrite)
            out("Encrypted the backup to %s." % _safe_path(target, "output"))
        else:
            data = read_private_file(source, "encrypted backup", MAX_ENCRYPTED_BYTES)
            plaintext = decrypt_bytes(data, key)
            write_private_file(target, plaintext, overwrite=overwrite)
            out("Decrypted the backup to %s." % _safe_path(target, "output"))
    except BackupCryptoError as error:
        out("Error: %s." % error)
        return 1
    return 0


def run(argv: list[str] | None = None, out=print) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        out("Error: bad arguments.")
        return 1
    command, rest = args[0], args[1:]
    if command == "keygen":
        return _command_keygen(rest, out)
    if command in ("encrypt", "decrypt"):
        return _command_crypt(command, rest, out)
    out("Error: bad arguments.")
    return 1


def main(argv: list[str] | None = None, out=print) -> int:
    try:
        return run(argv, out=out)
    except Exception:
        out("Error: backup encryption failed.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
