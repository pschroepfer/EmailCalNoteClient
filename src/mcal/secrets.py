"""Secret storage backed by the OS keychain (via keyring)."""
from __future__ import annotations

import json

import keyring

SERVICE = "mcal"


def set_password(email: str, password: str) -> None:
    keyring.set_password(SERVICE, f"password:{email}", password)


def get_password(email: str) -> str | None:
    return keyring.get_password(SERVICE, f"password:{email}")


def set_token(email: str, token: dict) -> None:
    keyring.set_password(SERVICE, f"oauth:{email}", json.dumps(token))


def get_token(email: str) -> dict | None:
    raw = keyring.get_password(SERVICE, f"oauth:{email}")
    return json.loads(raw) if raw else None


def delete_account_secrets(email: str) -> None:
    for key in (f"password:{email}", f"oauth:{email}"):
        try:
            keyring.delete_password(SERVICE, key)
        except keyring.errors.PasswordDeleteError:
            pass
