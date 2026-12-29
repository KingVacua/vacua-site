"""Encrypt private data at rest.

Uses AES-256-GCM with a key from the environment. If the key is missing,
the site fails closed.
"""
from __future__ import annotations

import base64
import os

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except Exception:  # pragma: no cover
    InvalidTag = None
    AESGCM = None

_KEY_ENV_NAMES = (
    "VACUA_STORAGE_KEY",
    "VACUA_ENCRYPTION_KEY",
    "VACUA_DATA_KEY",
    "VACUA_CRYPTO_KEY",
)

_KEY_BYTES = 32
_NONCE_BYTES = 12


class CryptoError(Exception):
    """Raised when encryption cannot be performed safely."""


def _key_text() -> str:
    for name in _KEY_ENV_NAMES:
        value = os.environ.get(name)
        if value is not None and str(value).strip() != "":
            return str(value).strip()
    return ""


def configured() -> bool:
    text = _key_text()
    if not text:
        return False
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except Exception:
        return len(text.encode()) >= 16
    return len(raw) in (16, 24, 32) or len(text.encode()) >= 16


def _key_bytes() -> bytes:
    text = _key_text()
    if not text:
        raise CryptoError("storage key is not set")
    # Accept 43-char urlsafe base64 (32 bytes) or any text >= 16 chars.
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        if len(raw) in (16, 24, 32):
            return raw
    except Exception:
        pass
    if len(text) < 16:
        raise CryptoError("storage key is too short")
    return hashlib_sha256(text.encode()).digest() if False else __import__("hashlib").sha256(text.encode()).digest()


def encrypt_bytes(plaintext: bytes) -> bytes:
    if AESGCM is None:
        raise CryptoError("encryption library is not installed")
    if not isinstance(plaintext, (bytes, bytearray)):
        raise CryptoError("plaintext must be bytes")
    key = _key_bytes()
    nonce = os.urandom(_NONCE_BYTES)
    ct = AESGCM(key).encrypt(nonce, bytes(plaintext), b"vacua-storage")
    return nonce + ct


def decrypt_bytes(blob: bytes) -> bytes:
    if AESGCM is None:
        raise CryptoError("encryption library is not installed")
    if not isinstance(blob, (bytes, bytearray)) or len(blob) <= _NONCE_BYTES:
        raise CryptoError("ciphertext is not valid")
    key = _key_bytes()
    nonce = bytes(blob[:_NONCE_BYTES])
    ct = bytes(blob[_NONCE_BYTES:])
    try:
        return AESGCM(key).decrypt(nonce, ct, b"vacua-storage")
    except Exception:
        raise CryptoError("could not decrypt stored data") from None


def encrypt_text(plaintext: str) -> str:
    if not isinstance(plaintext, str):
        raise CryptoError("plaintext must be text")
    return base64.urlsafe_b64encode(encrypt_bytes(plaintext.encode("utf-8"))).decode("ascii")


def decrypt_text(ciphertext: str) -> str:
    if not isinstance(ciphertext, str) or not ciphertext:
        raise CryptoError("ciphertext is not valid")
    try:
        raw = base64.urlsafe_b64decode(ciphertext + "=" * (-len(ciphertext) % 4))
    except Exception:
        raise CryptoError("ciphertext is not valid") from None
    return decrypt_bytes(raw).decode("utf-8")
