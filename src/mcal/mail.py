"""IMAP (read) and SMTP (send) operations, with XOAUTH2 and password auth."""
from __future__ import annotations

import base64
import mimetypes
import smtplib
from contextlib import contextmanager
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from imap_tools import AND, MailBox, MailboxLoginError, MailMessageFlags

from . import oauth
from . import secrets as secret_store
from .config import Account


class MailError(Exception):
    pass


FLAG_MAP = {
    "seen": MailMessageFlags.SEEN,
    "read": MailMessageFlags.SEEN,
    "flagged": MailMessageFlags.FLAGGED,
    "starred": MailMessageFlags.FLAGGED,
    "answered": MailMessageFlags.ANSWERED,
    "draft": MailMessageFlags.DRAFT,
}


def _password(account: Account) -> str:
    pw = secret_store.get_password(account.email)
    if not pw:
        raise MailError(f"No stored password for {account.email}. Run: mcal account add {account.email}")
    return pw


@contextmanager
def open_mailbox(account: Account, folder: str | None = "INBOX"):
    mailbox = MailBox(account.imap_host, account.imap_port)
    try:
        if account.auth == "oauth":
            token = oauth.get_access_token(account)
            mailbox.xoauth2(account.email, token, initial_folder=folder)
        else:
            pw = _password(account)
            try:
                mailbox.login(account.login_user, pw, initial_folder=folder)
            except MailboxLoginError:
                # iCloud sometimes wants just the local part as username
                if account.provider == "icloud" and "@" in account.login_user:
                    mailbox = MailBox(account.imap_host, account.imap_port)
                    mailbox.login(account.login_user.split("@")[0], pw, initial_folder=folder)
                else:
                    raise
        yield mailbox
    finally:
        try:
            mailbox.logout()
        except Exception:
            pass


def _summary(msg, folder: str) -> dict:
    return {
        "uid": msg.uid,
        "folder": folder,
        "date": msg.date.isoformat() if msg.date else msg.date_str,
        "from": msg.from_,
        "to": list(msg.to),
        "subject": msg.subject,
        "unread": MailMessageFlags.SEEN not in msg.flags,
        "flagged": MailMessageFlags.FLAGGED in msg.flags,
    }


def list_folders(account: Account) -> list[dict]:
    with open_mailbox(account, folder=None) as mb:
        return [{"name": f.name, "flags": list(f.flags)} for f in mb.folder.list()]


def list_messages(account: Account, folder: str = "INBOX", limit: int = 20, unread_only: bool = False) -> list[dict]:
    criteria = AND(seen=False) if unread_only else "ALL"
    with open_mailbox(account, folder) as mb:
        return [
            _summary(m, folder)
            for m in mb.fetch(criteria, limit=limit, reverse=True, mark_seen=False, headers_only=True, bulk=True)
        ]


def search_messages(account: Account, query: str, folder: str = "INBOX", limit: int = 20) -> list[dict]:
    with open_mailbox(account, folder) as mb:
        return [
            _summary(m, folder)
            for m in mb.fetch(AND(text=query), limit=limit, reverse=True, mark_seen=False, headers_only=True, bulk=True)
        ]


def get_message(account: Account, uid: str, folder: str = "INBOX", mark_seen: bool = False) -> dict:
    with open_mailbox(account, folder) as mb:
        for msg in mb.fetch(AND(uid=uid), mark_seen=mark_seen):
            data = _summary(msg, folder)
            data.update(
                {
                    "cc": list(msg.cc),
                    "reply_to": list(msg.reply_to),
                    "attachments": [
                        {"filename": a.filename, "content_type": a.content_type, "size": len(a.payload)}
                        for a in msg.attachments
                    ],
                    "body": msg.text or msg.html or "",
                }
            )
            return data
    raise MailError(f"No message with UID {uid} in {folder}")


def send_message(
    account: Account,
    to: list[str],
    subject: str,
    body: str,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    attachments: list[str] | None = None,
) -> dict:
    msg = EmailMessage()
    msg["From"] = account.email
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    msg.set_content(body)

    for path_str in attachments or []:
        path = Path(path_str).expanduser()
        if not path.is_file():
            raise MailError(f"Attachment not found: {path}")
        ctype, _ = mimetypes.guess_type(path.name)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)

    recipients = list(to) + list(cc or []) + list(bcc or [])

    if account.smtp_ssl:
        smtp: smtplib.SMTP = smtplib.SMTP_SSL(account.smtp_host, account.smtp_port, timeout=30)
    else:
        smtp = smtplib.SMTP(account.smtp_host, account.smtp_port, timeout=30)
        smtp.starttls()
    try:
        smtp.ehlo()
        if account.auth == "oauth":
            token = oauth.get_access_token(account)
            auth_string = f"user={account.email}\x01auth=Bearer {token}\x01\x01"
            smtp.auth("XOAUTH2", lambda challenge=None: auth_string, initial_response_ok=True)
        else:
            smtp.login(account.login_user, _password(account))
        smtp.send_message(msg, from_addr=account.email, to_addrs=recipients)
    finally:
        smtp.quit()
    return {"status": "sent", "to": recipients, "subject": subject, "message_id": msg["Message-ID"]}


def move_messages(account: Account, uids: list[str], dest_folder: str, folder: str = "INBOX") -> dict:
    with open_mailbox(account, folder) as mb:
        mb.move(uids, dest_folder)
    return {"status": "moved", "uids": uids, "from": folder, "to": dest_folder}


def delete_messages(account: Account, uids: list[str], folder: str = "INBOX") -> dict:
    with open_mailbox(account, folder) as mb:
        mb.delete(uids)
    return {"status": "deleted", "uids": uids, "folder": folder}


def flag_messages(account: Account, uids: list[str], flag: str, value: bool, folder: str = "INBOX") -> dict:
    flag_lower = flag.lower()
    if flag_lower not in FLAG_MAP:
        raise MailError(f"Unknown flag '{flag}'. Choose from: {', '.join(sorted(set(FLAG_MAP)))}")
    with open_mailbox(account, folder) as mb:
        mb.flag(uids, {FLAG_MAP[flag_lower]}, value)
    return {"status": "flagged", "uids": uids, "flag": flag_lower, "value": value, "folder": folder}
