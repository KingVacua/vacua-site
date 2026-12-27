"""Tests for encrypted store backups and the backup key."""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "backup_crypto.py"


def load_crypto():
    spec = importlib.util.spec_from_file_location("backup_crypto_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


crypto = load_crypto()


def a_key():
    return crypto.key_bytes_from_text(crypto.generate_key_text())


def test_generated_keys_are_valid_and_different():
    first = crypto.generate_key_text()
    second = crypto.generate_key_text()
    assert len(first) == 43
    assert first != second
    assert len(crypto.key_bytes_from_text(first)) == 32
    assert len(crypto.key_bytes_from_text(second)) == 32


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "short",
        "x" * 42,
        "x" * 44,
        "=" * 43,
        "a" * 42 + "!",
        None,
        123,
    ],
)
def test_bad_key_text_is_refused(value):
    with pytest.raises(crypto.BackupCryptoError, match="backup key"):
        crypto.key_bytes_from_text(value)


def test_key_from_setting_names_missing_and_bad_values_without_echo():
    with pytest.raises(crypto.BackupCryptoError) as missing:
        crypto.key_from_setting({})
    assert str(missing.value) == "VACUA_BACKUP_KEY is not set"

    secret = "NOT-A-KEY-SECRET-VALUE"
    with pytest.raises(crypto.BackupCryptoError) as bad:
        crypto.key_from_setting({"VACUA_BACKUP_KEY": secret})
    assert str(bad.value) == "VACUA_BACKUP_KEY is not valid"
    assert secret not in str(bad.value)

    with pytest.raises(crypto.BackupCryptoError) as wrong_type:
        crypto.key_from_setting({"VACUA_BACKUP_KEY": 42})
    assert str(wrong_type.value) == "VACUA_BACKUP_KEY is not valid"

    key = crypto.generate_key_text()
    assert len(crypto.key_from_setting({"VACUA_BACKUP_KEY": "  " + key + "\n"})) == 32


def test_encrypt_then_decrypt_returns_the_same_bytes():
    key = a_key()
    plaintext = b'{"tables": {"waitlist": [{"email": "private@example.com"}]}}\n'
    first = crypto.encrypt_bytes(plaintext, key)
    second = crypto.encrypt_bytes(plaintext, key)

    assert first != second
    assert plaintext not in first
    assert b"private@example.com" not in first
    envelope = json.loads(first.decode("utf-8"))
    assert set(envelope) == {
        "format",
        "version",
        "algorithm",
        "nonce",
        "ciphertext",
    }
    assert envelope["format"] == "vacua-backup-encrypted"
    assert envelope["version"] == 1
    assert envelope["algorithm"] == "AES-256-GCM"
    assert crypto.is_encrypted_bytes(first) is True
    assert crypto.is_encrypted_bytes(plaintext) is False
    assert crypto.decrypt_bytes(first, key) == plaintext
    assert crypto.decrypt_bytes(second, key) == plaintext


def test_empty_plaintext_still_round_trips():
    key = a_key()
    encrypted = crypto.encrypt_bytes(b"", key)
    assert crypto.decrypt_bytes(encrypted, key) == b""


def test_wrong_key_and_changed_bytes_are_refused_plainly():
    key = a_key()
    wrong = a_key()
    encrypted = crypto.encrypt_bytes(b"private backup data\n", key)

    with pytest.raises(crypto.BackupCryptoError) as wrong_key:
        crypto.decrypt_bytes(encrypted, wrong)
    assert str(wrong_key.value) == "the backup key is wrong or the file was changed"

    envelope = json.loads(encrypted.decode("utf-8"))
    raw = bytearray(crypto._decode(envelope["ciphertext"], "backup data"))
    raw[0] ^= 1
    envelope["ciphertext"] = crypto._encode(bytes(raw))
    changed = (json.dumps(envelope) + "\n").encode("utf-8")
    with pytest.raises(crypto.BackupCryptoError) as tampered:
        crypto.decrypt_bytes(changed, key)
    assert str(tampered.value) == "the backup key is wrong or the file was changed"
    assert "private backup data" not in str(tampered.value)


@pytest.mark.parametrize(
    "make_bad",
    [
        lambda e: json.dumps({"format": "other", "version": 1}).encode(),
        lambda e: json.dumps({**e, "version": 2}).encode(),
        lambda e: json.dumps({**e, "version": True}).encode(),
        lambda e: json.dumps({**e, "algorithm": "none"}).encode(),
        lambda e: json.dumps({**e, "extra": "x"}).encode(),
        lambda e: json.dumps({k: v for k, v in e.items() if k != "nonce"}).encode(),
        lambda e: json.dumps({**e, "nonce": "AAAA"}).encode(),
        lambda e: json.dumps({**e, "ciphertext": "AAAA"}).encode(),
        lambda e: json.dumps({**e, "ciphertext": "not base64!"}).encode(),
        lambda e: b"not json",
        lambda e: b"",
    ],
)
def test_bad_envelopes_are_refused(make_bad):
    key = a_key()
    envelope = json.loads(crypto.encrypt_bytes(b"data", key).decode("utf-8"))
    with pytest.raises(crypto.BackupCryptoError):
        crypto.decrypt_bytes(make_bad(envelope), key)


def test_oversized_plaintext_and_encrypted_data_are_refused(monkeypatch):
    key = a_key()
    monkeypatch.setattr(crypto, "MAX_PLAINTEXT_BYTES", 8)
    with pytest.raises(crypto.BackupCryptoError) as large:
        crypto.encrypt_bytes(b"x" * 9, key)
    assert str(large.value) == "the backup file is too large"

    encrypted = crypto.encrypt_bytes(b"data", key)
    monkeypatch.setattr(crypto, "MAX_ENCRYPTED_BYTES", 10)
    with pytest.raises(crypto.BackupCryptoError) as too_large:
        crypto.decrypt_bytes(encrypted, key)
    assert str(too_large.value) == "the encrypted backup is too large"
    assert crypto.is_encrypted_bytes(encrypted) is False


def test_bad_key_bytes_are_refused_for_encrypt_and_decrypt():
    encrypted = crypto.encrypt_bytes(b"data", a_key())
    for bad_key in (b"", b"short", "x" * 32, None):
        with pytest.raises(crypto.BackupCryptoError):
            crypto.encrypt_bytes(b"data", bad_key)
        with pytest.raises(crypto.BackupCryptoError):
            crypto.decrypt_bytes(encrypted, bad_key)


def test_key_file_read_write_and_refusals(tmp_path):
    key_path = tmp_path / "backup-key.txt"
    key_text = crypto.generate_key_text()
    target = crypto.write_private_file(key_path, (key_text + "\n").encode("utf-8"))
    assert target == key_path
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
    assert len(crypto.read_key_file(str(key_path))) == 32

    with pytest.raises(crypto.BackupCryptoError, match="already exists"):
        crypto.write_private_file(key_path, b"other\n")
    assert key_path.read_text(encoding="utf-8") == key_text + "\n"
    crypto.write_private_file(key_path, b"replaced\n", overwrite=True)
    assert key_path.read_text(encoding="utf-8") == "replaced\n"

    link = tmp_path / "link.txt"
    link.symlink_to(key_path)
    with pytest.raises(crypto.BackupCryptoError) as symlink:
        crypto.read_key_file(str(link))
    assert "symlink" in str(symlink.value)
    with pytest.raises(crypto.BackupCryptoError) as out_link:
        crypto.write_private_file(str(link), b"data", overwrite=True)
    assert "symlink" in str(out_link.value)

    missing = tmp_path / "missing.txt"
    with pytest.raises(crypto.BackupCryptoError, match="missing"):
        crypto.read_key_file(str(missing))

    bad = tmp_path / "bad.txt"
    bad.write_text("not a key\n", encoding="utf-8")
    with pytest.raises(crypto.BackupCryptoError, match="backup key is not valid"):
        crypto.read_key_file(str(bad))

    folder = tmp_path / "folder"
    folder.mkdir()
    with pytest.raises(crypto.BackupCryptoError, match="not a regular file"):
        crypto.read_key_file(str(folder))

    huge = tmp_path / "huge.txt"
    huge.write_bytes(b"x" * (crypto.MAX_KEY_FILE_BYTES + 1))
    with pytest.raises(crypto.BackupCryptoError, match="empty or too large"):
        crypto.read_key_file(str(huge))

    escape = tmp_path / "sub" / ".." / "escape.txt"
    with pytest.raises(crypto.BackupCryptoError, match="not allowed"):
        crypto.read_key_file(str(escape))


def test_cli_keygen_writes_a_key_without_printing_it(tmp_path):
    key_path = tmp_path / "keys" / "backup-key.txt"
    lines = []
    status = crypto.main(["keygen", "--out", str(key_path)], out=lines.append)
    assert status == 0, lines
    assert key_path.is_file()
    text = key_path.read_text(encoding="utf-8").strip()
    assert len(text) == 43
    output = "\n".join(lines)
    assert text not in output
    assert "Wrote a new backup key" in output

    again = []
    assert crypto.main(["keygen", "--out", str(key_path)], out=again.append) == 1
    assert "already exists" in again[0]


def test_cli_encrypt_and_decrypt_round_trip_with_key_file(tmp_path, monkeypatch):
    monkeypatch.delenv("VACUA_BACKUP_KEY", raising=False)
    key_path = tmp_path / "key.txt"
    assert crypto.main(["keygen", "--out", str(key_path)], out=lambda line: None) == 0
    source = tmp_path / "backup.json"
    source.write_text('{"email": "private@example.com"}\n', encoding="utf-8")
    encrypted = tmp_path / "backup.json.enc"
    decrypted = tmp_path / "backup.json.out"

    lines = []
    assert (
        crypto.main(
            ["encrypt", str(source), str(encrypted), "--key-file", str(key_path)],
            out=lines.append,
        )
        == 0
    ), lines
    raw = encrypted.read_bytes()
    assert b"private@example.com" not in raw
    assert stat.S_IMODE(encrypted.stat().st_mode) == 0o600
    assert "private@example.com" not in "\n".join(lines)

    lines = []
    assert (
        crypto.main(
            ["decrypt", str(encrypted), str(decrypted), "--key-file", str(key_path)],
            out=lines.append,
        )
        == 0
    ), lines
    assert decrypted.read_text(encoding="utf-8") == source.read_text(encoding="utf-8")
    assert "private@example.com" not in "\n".join(lines)

    lines = []
    assert (
        crypto.main(
            ["decrypt", str(encrypted), str(decrypted), "--key-file", str(key_path)],
            out=lines.append,
        )
        == 1
    )
    assert "already exists" in lines[0]


def test_cli_uses_environment_key_and_refuses_missing_key(tmp_path, monkeypatch):
    key = crypto.generate_key_text()
    source = tmp_path / "backup.json"
    source.write_bytes(b'{"ok": true}\n')
    target = tmp_path / "backup.json.enc"
    lines = []

    monkeypatch.delenv("VACUA_BACKUP_KEY", raising=False)
    assert crypto.main(["encrypt", str(source), str(target)], out=lines.append) == 1
    assert lines[-1] == "Error: VACUA_BACKUP_KEY is not set."
    assert not target.exists()

    lines = []
    monkeypatch.setenv("VACUA_BACKUP_KEY", key)
    assert crypto.main(["encrypt", str(source), str(target)], out=lines.append) == 0
    decrypted = tmp_path / "plain.json"
    lines = []
    assert crypto.main(["decrypt", str(target), str(decrypted)], out=lines.append) == 0
    assert decrypted.read_bytes() == source.read_bytes()


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["bogus"],
        ["keygen"],
        ["keygen", "--out"],
        ["encrypt"],
        ["encrypt", "one.json"],
        ["decrypt", "one", "two", "--bogus"],
        ["encrypt", "one", "two", "--key-file"],
        ["encrypt", "one", "two", "--key-file", "a", "--key-file", "b"],
    ],
)
def test_cli_bad_arguments_print_one_plain_error(args):
    lines = []
    assert crypto.main(args, out=lines.append) == 1
    assert len(lines) == 1
    assert lines[0].startswith("Error:")
    assert "Traceback" not in lines[0]


def test_cli_does_not_echo_secret_values_in_errors(tmp_path, monkeypatch):
    secret = "SECRET-token-value-0123456789"
    monkeypatch.setenv("VACUA_BACKUP_KEY", secret)
    source = tmp_path / "backup.json"
    source.write_text("data", encoding="utf-8")
    lines = []
    assert (
        crypto.main(
            ["encrypt", str(source), str(tmp_path / "out.enc")], out=lines.append
        )
        == 1
    )
    assert lines == ["Error: VACUA_BACKUP_KEY is not valid."]
    assert secret not in lines[0]


def test_cli_bad_arguments_subprocess_has_no_traceback_or_stderr():
    answer = subprocess.run(
        [sys.executable, str(SCRIPT), "encrypt", "--token", "SECRET-arg"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert answer.returncode == 1, answer.stdout + answer.stderr
    assert answer.stderr == ""
    assert answer.stdout.strip() == "Error: bad arguments."
    assert "SECRET-arg" not in answer.stdout


def test_encrypted_backup_restores_with_the_existing_restore_script(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "store_roundtrip_check_under_test",
        ROOT / "scripts" / "store_roundtrip_check.py",
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    backup_store = module.backup_store
    restore_store = module.restore_store

    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    plain = tmp_path / "backup.json"
    encrypted = tmp_path / "backup.json.enc"
    decrypted = tmp_path / "decrypted.json"
    key = crypto.generate_key_text()

    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(source))
    module.fill_sample_store()
    lines = []
    assert backup_store.run(str(plain), out=lines.append) == 0, lines

    monkeypatch.delenv("VACUA_BACKUP_KEY", raising=False)
    lines = []
    assert crypto.main(["encrypt", str(plain), str(encrypted)], out=lines.append) == 1
    assert lines == ["Error: VACUA_BACKUP_KEY is not set."]
    assert not encrypted.exists()

    monkeypatch.setenv("VACUA_BACKUP_KEY", key)
    assert (
        crypto.main(["encrypt", str(plain), str(encrypted)], out=lambda line: None)
        == 0
    )
    assert (
        crypto.main(["decrypt", str(encrypted), str(decrypted)], out=lambda line: None)
        == 0
    )
    plain.unlink()
    monkeypatch.setenv("DATABASE_URL", "sqlite://" + str(target))
    lines = []
    assert restore_store.run(str(decrypted), out=lines.append) == 0, lines
    assert target.is_file()
    assert module._sqlite_rows(
        target, "waitlist", module.COMPARE_COLUMNS["waitlist"]
    )
