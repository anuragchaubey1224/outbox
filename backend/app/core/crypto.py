"""Encryption for the mail passwords we have to keep.

A Gmail app password is a standing credential to someone's whole mailbox. It is stored
encrypted so that a leaked database dump, a stray backup or a shared screen does not hand
anyone's inbox over. The key lives only in the environment, never in the database, so the
two have to be stolen separately.
"""

from __future__ import annotations

import base64
import os

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


class CryptoNotConfigured(RuntimeError):
    pass


class DecryptionFailed(RuntimeError):
    pass


def generate_key() -> str:
    """A fresh key, for `outbox keygen`. Losing it means every stored password is unreadable."""
    return Fernet.generate_key().decode("utf-8")


def _fernet() -> Fernet:
    key = settings.encryption_key or os.environ.get("ENCRYPTION_KEY")
    if not key:
        raise CryptoNotConfigured(
            "ENCRYPTION_KEY is not set, so mail passwords cannot be stored safely.\n"
            "Generate one with:  uv run python cli.py keygen\n"
            "then put it in .env. Keep it out of the repo and do not change it later — "
            "every password already stored was encrypted with it."
        )
    try:
        raw = key.encode("utf-8")
        if len(base64.urlsafe_b64decode(raw)) != 32:
            raise ValueError("wrong length")
        return Fernet(raw)
    except Exception as exc:  # noqa: BLE001 — any malformed key is the same problem
        raise CryptoNotConfigured(
            "ENCRYPTION_KEY is not a valid Fernet key. Regenerate it with "
            "`uv run python cli.py keygen`."
        ) from exc


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt(ciphertext: str) -> str:
    try:
        return _fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise DecryptionFailed(
            "A stored mail password could not be decrypted. ENCRYPTION_KEY has almost "
            "certainly changed since it was saved — restore the old key, or have the owner "
            "enter their app password again."
        ) from exc
