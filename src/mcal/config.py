"""TOML config and account registry at ~/.config/mcal/config.toml."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, asdict
from pathlib import Path

import tomli_w

from .providers import PROVIDERS

CONFIG_DIR = Path(os.environ.get("MCAL_CONFIG_DIR", str(Path.home() / ".config" / "mcal")))
CONFIG_PATH = CONFIG_DIR / "config.toml"


class ConfigError(Exception):
    pass


@dataclass
class Account:
    email: str
    provider: str  # gmail | icloud | generic
    auth: str  # oauth | password
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    smtp_ssl: bool
    caldav_url: str | None = None
    username: str | None = None  # login username if different from email

    @property
    def login_user(self) -> str:
        return self.username or self.email

    @classmethod
    def from_provider(cls, email: str, provider_name: str, username: str | None = None) -> "Account":
        p = PROVIDERS[provider_name]
        caldav_url = p.caldav_url.format(email=email) if p.caldav_url else None
        return cls(
            email=email,
            provider=p.name,
            auth=p.auth,
            imap_host=p.imap_host,
            imap_port=p.imap_port,
            smtp_host=p.smtp_host,
            smtp_port=p.smtp_port,
            smtp_ssl=p.smtp_ssl,
            caldav_url=caldav_url,
            username=username,
        )


def _load_raw() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    with open(CONFIG_PATH, "rb") as f:
        return tomllib.load(f)


def _save_raw(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    # Strip None values: TOML has no null
    def clean(obj):
        if isinstance(obj, dict):
            return {k: clean(v) for k, v in obj.items() if v is not None}
        return obj

    with open(CONFIG_PATH, "wb") as f:
        tomli_w.dump(clean(cfg), f)
    CONFIG_PATH.chmod(0o600)


def list_accounts() -> dict[str, Account]:
    cfg = _load_raw()
    out: dict[str, Account] = {}
    for email, data in cfg.get("accounts", {}).items():
        fields = {k: data.get(k) for k in Account.__dataclass_fields__ if k in data}
        fields["email"] = email
        out[email] = Account(**fields)
    return out


def get_default_account_name() -> str | None:
    return _load_raw().get("default_account")


def get_account(name: str | None = None) -> Account:
    accounts = list_accounts()
    if not accounts:
        raise ConfigError("No accounts configured. Run `mcal account add` first.")
    if name is None:
        name = get_default_account_name() or next(iter(accounts))
    if name in accounts:
        return accounts[name]
    # Allow prefix/substring match for convenience
    matches = [a for a in accounts if name in a]
    if len(matches) == 1:
        return accounts[matches[0]]
    if len(matches) > 1:
        raise ConfigError(f"Ambiguous account '{name}': matches {', '.join(matches)}")
    raise ConfigError(f"Unknown account '{name}'. Known: {', '.join(accounts)}")


def save_account(account: Account, make_default: bool = False) -> None:
    cfg = _load_raw()
    accounts = cfg.setdefault("accounts", {})
    data = asdict(account)
    data.pop("email")
    accounts[account.email] = data
    if make_default or "default_account" not in cfg:
        cfg["default_account"] = account.email
    _save_raw(cfg)


def remove_account(email: str) -> bool:
    cfg = _load_raw()
    accounts = cfg.get("accounts", {})
    if email not in accounts:
        return False
    del accounts[email]
    if cfg.get("default_account") == email:
        cfg.pop("default_account")
        if accounts:
            cfg["default_account"] = next(iter(accounts))
    _save_raw(cfg)
    return True


def get_oauth_override() -> dict:
    """Optional [oauth] section to override the built-in Google client."""
    return _load_raw().get("oauth", {})
