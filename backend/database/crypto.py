"""Fernet-based symmetric encryption for application secrets."""
from __future__ import annotations

import base64
import binascii

from cryptography.fernet import Fernet, InvalidToken

from config import get_settings


def _fernet() -> Fernet:
    encoded = get_settings().encryption_key.encode("ascii")
    try:
        decoded = base64.b64decode(encoded, altchars=b"-_", validate=True)
    except (ValueError, binascii.Error) as exc:
        raise RuntimeError("ENCRYPTION_KEY must be a URL-safe base64 key") from exc
    if len(decoded) != 32:
        raise RuntimeError("ENCRYPTION_KEY must decode to exactly 32 bytes")
    return Fernet(encoded)


def encrypt_password(plain: str) -> str:
    if plain == "":
        return ""
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_password(token: str) -> str:
    if token == "":
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValueError(
            "Stored password cannot be decrypted with the current ENCRYPTION_KEY"
        ) from exc


def encrypt_secret(plain: str) -> str:
    """Encrypt any application secret or private payload with the installation key."""
    return encrypt_password(plain)


def decrypt_secret(token: str) -> str:
    """Decrypt a secret without exposing it to callers that only need metadata."""
    return decrypt_password(token)
