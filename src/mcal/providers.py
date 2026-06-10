"""Provider presets: server hosts/ports and auth type per provider."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    name: str
    auth: str  # "oauth" or "password"
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    smtp_ssl: bool  # True = implicit TLS, False = STARTTLS
    caldav_url: str | None  # may contain {email} placeholder


GMAIL = Provider(
    name="gmail",
    auth="oauth",
    imap_host="imap.gmail.com",
    imap_port=993,
    smtp_host="smtp.gmail.com",
    smtp_port=465,
    smtp_ssl=True,
    caldav_url="https://apidata.googleusercontent.com/caldav/v2/{email}/user/",
)

ICLOUD = Provider(
    name="icloud",
    auth="password",
    imap_host="imap.mail.me.com",
    imap_port=993,
    smtp_host="smtp.mail.me.com",
    smtp_port=587,
    smtp_ssl=False,
    caldav_url="https://caldav.icloud.com/",
)

PROVIDERS: dict[str, Provider] = {"gmail": GMAIL, "icloud": ICLOUD}

_DOMAIN_MAP = {
    "gmail.com": "gmail",
    "googlemail.com": "gmail",
    "icloud.com": "icloud",
    "me.com": "icloud",
    "mac.com": "icloud",
}


def detect_provider(email: str) -> str | None:
    """Guess the provider from the email domain. Returns None for unknown domains."""
    domain = email.rsplit("@", 1)[-1].lower()
    return _DOMAIN_MAP.get(domain)
