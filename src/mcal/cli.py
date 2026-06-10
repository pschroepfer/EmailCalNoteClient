"""mcal: headless email + calendar client CLI."""
from __future__ import annotations

import functools
import sys
from datetime import datetime, timedelta

import typer
from dateutil import parser as dtparser

from . import cal as calmod
from . import config, mail, oauth, output
from . import secrets as secret_store
from .providers import PROVIDERS, detect_provider

app = typer.Typer(no_args_is_help=True, help="Headless email + calendar client (IMAP/SMTP/CalDAV).")
account_app = typer.Typer(no_args_is_help=True, help="Manage accounts.")
mail_app = typer.Typer(no_args_is_help=True, help="Email (IMAP/SMTP).")
cal_app = typer.Typer(no_args_is_help=True, help="Calendar (CalDAV).")
app.add_typer(account_app, name="account")
app.add_typer(mail_app, name="mail")
app.add_typer(cal_app, name="cal")

AccountOpt = typer.Option(None, "--account", "-a", help="Account email (default: configured default account).")
FolderOpt = typer.Option("INBOX", "--folder", "-f", help="IMAP folder.")


@app.callback()
def main(
    json_out: bool = typer.Option(False, "--json", help="Emit JSON instead of tables (place before subcommand)."),
):
    output.set_json_mode(json_out)


def handle_errors(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (config.ConfigError, mail.MailError, calmod.CalendarError, oauth.OAuthError) as exc:
            output.print_error(str(exc))
            raise typer.Exit(1)

    return wrapper


def _parse_dt(value: str, label: str) -> datetime:
    try:
        return dtparser.parse(value)
    except (ValueError, OverflowError) as exc:
        raise typer.BadParameter(f"Could not parse {label} '{value}': {exc}")


# ---------------------------------------------------------------- account ---


@account_app.command("add")
@handle_errors
def account_add(
    email: str = typer.Argument(None, help="Email address (prompted if omitted)."),
    provider: str = typer.Option(None, "--provider", help="gmail | icloud | generic (auto-detected from domain)."),
    username: str = typer.Option(None, "--username", help="Login username if different from the email address."),
    skip_verify: bool = typer.Option(False, "--skip-verify", help="Save without testing the IMAP connection."),
):
    """Add (or re-authenticate) an account. Interactive wizard."""
    if not email:
        email = typer.prompt("Email address")
    email = email.strip().lower()

    if not provider:
        provider = detect_provider(email)
    if not provider:
        provider = typer.prompt("Provider (gmail / icloud / generic)", default="generic").strip().lower()

    if provider in PROVIDERS:
        account = config.Account.from_provider(email, provider, username=username)
    elif provider == "generic":
        imap_host = typer.prompt("IMAP host")
        imap_port = int(typer.prompt("IMAP port", default="993"))
        smtp_host = typer.prompt("SMTP host")
        smtp_port = int(typer.prompt("SMTP port", default="587"))
        smtp_ssl = smtp_port == 465
        caldav_url = typer.prompt("CalDAV URL (blank to skip calendar)", default="") or None
        account = config.Account(
            email=email,
            provider="generic",
            auth="password",
            imap_host=imap_host,
            imap_port=imap_port,
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            smtp_ssl=smtp_ssl,
            caldav_url=caldav_url,
            username=username,
        )
    else:
        raise config.ConfigError(f"Unknown provider '{provider}'. Choose gmail, icloud, or generic.")

    if account.auth == "oauth":
        oauth.authorize_interactive(email)
    else:
        if account.provider == "icloud":
            typer.echo("iCloud requires an app-specific password: create one at https://account.apple.com/sign-in")
        password = typer.prompt("App-specific password" if account.provider == "icloud" else "Password", hide_input=True)
        secret_store.set_password(email, password)

    if not skip_verify:
        typer.echo("Verifying IMAP connection...")
        mail.list_folders(account)
        typer.echo("IMAP connection OK.")

    config.save_account(account)
    output.print_result(f"Account {email} ({account.provider}) saved.")


@account_app.command("list")
@handle_errors
def account_list():
    """List configured accounts."""
    default = config.get_default_account_name()
    items = [
        {
            "email": email,
            "provider": acct.provider,
            "auth": acct.auth,
            "caldav": bool(acct.caldav_url),
            "default": email == default,
        }
        for email, acct in config.list_accounts().items()
    ]
    output.print_items(
        items,
        [("email", "Email"), ("provider", "Provider"), ("auth", "Auth"), ("caldav", "Calendar"), ("default", "Default")],
        title="Accounts",
    )


@account_app.command("remove")
@handle_errors
def account_remove(email: str = typer.Argument(..., help="Account email to remove.")):
    """Remove an account and its stored credentials."""
    if not config.remove_account(email):
        raise config.ConfigError(f"Unknown account '{email}'")
    secret_store.delete_account_secrets(email)
    output.print_result(f"Account {email} removed.")


@account_app.command("set-default")
@handle_errors
def account_set_default(email: str = typer.Argument(..., help="Account email to make the default.")):
    """Set the default account."""
    account = config.get_account(email)
    config.save_account(account, make_default=True)
    output.print_result(f"Default account is now {account.email}.")


# ------------------------------------------------------------------- mail ---

MAIL_COLUMNS = [
    ("uid", "UID"),
    ("date", "Date"),
    ("from", "From"),
    ("subject", "Subject"),
    ("unread", "Unread"),
]


@mail_app.command("folders")
@handle_errors
def mail_folders(account: str = AccountOpt):
    """List IMAP folders."""
    acct = config.get_account(account)
    output.print_items(mail.list_folders(acct), [("name", "Folder"), ("flags", "Flags")], title=f"Folders ({acct.email})")


@mail_app.command("list")
@handle_errors
def mail_list(
    account: str = AccountOpt,
    folder: str = FolderOpt,
    limit: int = typer.Option(20, "--limit", "-n", help="Max messages to show."),
    unread: bool = typer.Option(False, "--unread", help="Only unread messages."),
):
    """List recent messages (newest first)."""
    acct = config.get_account(account)
    items = mail.list_messages(acct, folder=folder, limit=limit, unread_only=unread)
    output.print_items(items, MAIL_COLUMNS, title=f"{folder} ({acct.email})")


@mail_app.command("search")
@handle_errors
def mail_search(
    query: str = typer.Argument(..., help="Text to search (headers + body)."),
    account: str = AccountOpt,
    folder: str = FolderOpt,
    limit: int = typer.Option(20, "--limit", "-n"),
):
    """Search messages by text."""
    acct = config.get_account(account)
    items = mail.search_messages(acct, query, folder=folder, limit=limit)
    output.print_items(items, MAIL_COLUMNS, title=f"Search '{query}' in {folder} ({acct.email})")


@mail_app.command("read")
@handle_errors
def mail_read(
    uid: str = typer.Argument(..., help="Message UID (from `mail list`)."),
    account: str = AccountOpt,
    folder: str = FolderOpt,
    mark_seen: bool = typer.Option(False, "--mark-seen", help="Mark the message as read."),
):
    """Read a full message."""
    acct = config.get_account(account)
    output.print_detail(mail.get_message(acct, uid, folder=folder, mark_seen=mark_seen), body_key="body")


@mail_app.command("send")
@handle_errors
def mail_send(
    to: list[str] = typer.Option(..., "--to", help="Recipient (repeatable)."),
    subject: str = typer.Option(..., "--subject", "-s"),
    body: str = typer.Option(None, "--body", "-b", help="Message body (reads stdin if omitted)."),
    cc: list[str] = typer.Option(None, "--cc"),
    bcc: list[str] = typer.Option(None, "--bcc"),
    attach: list[str] = typer.Option(None, "--attach", help="File to attach (repeatable)."),
    account: str = AccountOpt,
):
    """Send an email."""
    acct = config.get_account(account)
    if body is None:
        if sys.stdin.isatty():
            raise typer.BadParameter("Provide --body or pipe the body via stdin.")
        body = sys.stdin.read()
    result = mail.send_message(acct, to=to, subject=subject, body=body, cc=cc or [], bcc=bcc or [], attachments=attach or [])
    output.print_result(result if output.json_mode() else f"Sent '{subject}' to {', '.join(result['to'])}")


@mail_app.command("move")
@handle_errors
def mail_move(
    uids: list[str] = typer.Argument(..., help="Message UID(s)."),
    dest: str = typer.Option(..., "--to-folder", help="Destination folder."),
    account: str = AccountOpt,
    folder: str = FolderOpt,
):
    """Move messages to another folder."""
    acct = config.get_account(account)
    result = mail.move_messages(acct, uids, dest, folder=folder)
    output.print_result(result if output.json_mode() else f"Moved {len(uids)} message(s) from {folder} to {dest}")


@mail_app.command("delete")
@handle_errors
def mail_delete(
    uids: list[str] = typer.Argument(..., help="Message UID(s)."),
    account: str = AccountOpt,
    folder: str = FolderOpt,
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation."),
):
    """Delete messages."""
    acct = config.get_account(account)
    if not yes and not output.json_mode():
        typer.confirm(f"Delete {len(uids)} message(s) from {folder}?", abort=True)
    result = mail.delete_messages(acct, uids, folder=folder)
    output.print_result(result if output.json_mode() else f"Deleted {len(uids)} message(s) from {folder}")


@mail_app.command("flag")
@handle_errors
def mail_flag(
    flag: str = typer.Argument(..., help="Flag: seen | flagged | answered | draft."),
    uids: list[str] = typer.Argument(..., help="Message UID(s)."),
    off: bool = typer.Option(False, "--off", help="Clear the flag instead of setting it."),
    account: str = AccountOpt,
    folder: str = FolderOpt,
):
    """Set or clear a flag on messages."""
    acct = config.get_account(account)
    result = mail.flag_messages(acct, uids, flag, not off, folder=folder)
    verb = "Cleared" if off else "Set"
    output.print_result(result if output.json_mode() else f"{verb} '{flag}' on {len(uids)} message(s) in {folder}")


# -------------------------------------------------------------------- cal ---

EVENT_COLUMNS = [
    ("start", "Start"),
    ("end", "End"),
    ("title", "Title"),
    ("calendar", "Calendar"),
    ("location", "Location"),
    ("uid", "UID"),
]


@cal_app.command("calendars")
@handle_errors
def cal_calendars(account: str = AccountOpt):
    """List calendars."""
    acct = config.get_account(account)
    output.print_items(calmod.list_calendars(acct), [("name", "Name"), ("url", "URL")], title=f"Calendars ({acct.email})")


@cal_app.command("agenda")
@handle_errors
def cal_agenda(
    account: str = AccountOpt,
    start: str = typer.Option(None, "--from", help="Range start (default: now)."),
    end: str = typer.Option(None, "--to", help="Range end (default: start + 7 days)."),
    calendar: str = typer.Option(None, "--calendar", "-c", help="Limit to one calendar."),
):
    """Show events in a date range (default: next 7 days)."""
    acct = config.get_account(account)
    start_dt = _parse_dt(start, "--from") if start else datetime.now()
    end_dt = _parse_dt(end, "--to") if end else start_dt + timedelta(days=7)
    items = calmod.agenda(acct, start_dt, end_dt, calendar_name=calendar)
    output.print_items(items, EVENT_COLUMNS, title=f"Agenda {start_dt:%Y-%m-%d} to {end_dt:%Y-%m-%d} ({acct.email})")


@cal_app.command("create")
@handle_errors
def cal_create(
    title: str = typer.Option(..., "--title", "-t"),
    start: str = typer.Option(..., "--start", help="e.g. '2026-06-12 14:00' or 'tomorrow 9am'."),
    end: str = typer.Option(None, "--end", help="Default: start + 1 hour."),
    calendar: str = typer.Option(None, "--calendar", "-c"),
    location: str = typer.Option(None, "--location", "-l"),
    description: str = typer.Option(None, "--description", "-d"),
    all_day: bool = typer.Option(False, "--all-day"),
    account: str = AccountOpt,
):
    """Create a calendar event."""
    acct = config.get_account(account)
    event = calmod.create_event(
        acct,
        title=title,
        start=_parse_dt(start, "--start"),
        end=_parse_dt(end, "--end") if end else None,
        calendar_name=calendar,
        location=location,
        description=description,
        all_day=all_day,
    )
    output.print_result(event if output.json_mode() else f"Created '{event['title']}' at {event['start']} (UID {event['uid']})")


@cal_app.command("edit")
@handle_errors
def cal_edit(
    uid: str = typer.Argument(..., help="Event UID (from `cal agenda`)."),
    title: str = typer.Option(None, "--title", "-t"),
    start: str = typer.Option(None, "--start"),
    end: str = typer.Option(None, "--end"),
    location: str = typer.Option(None, "--location", "-l"),
    description: str = typer.Option(None, "--description", "-d"),
    calendar: str = typer.Option(None, "--calendar", "-c"),
    account: str = AccountOpt,
):
    """Edit fields of an existing event."""
    acct = config.get_account(account)
    if not any(v is not None for v in (title, start, end, location, description)):
        raise typer.BadParameter("Nothing to change; pass at least one of --title/--start/--end/--location/--description.")
    event = calmod.edit_event(
        acct,
        uid,
        calendar_name=calendar,
        title=title,
        start=_parse_dt(start, "--start") if start else None,
        end=_parse_dt(end, "--end") if end else None,
        location=location,
        description=description,
    )
    output.print_result(event if output.json_mode() else f"Updated '{event['title']}' (UID {event['uid']})")


@cal_app.command("delete")
@handle_errors
def cal_delete(
    uid: str = typer.Argument(..., help="Event UID."),
    calendar: str = typer.Option(None, "--calendar", "-c"),
    account: str = AccountOpt,
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation."),
):
    """Delete an event."""
    acct = config.get_account(account)
    if not yes and not output.json_mode():
        typer.confirm(f"Delete event {uid}?", abort=True)
    result = calmod.delete_event(acct, uid, calendar_name=calendar)
    output.print_result(result if output.json_mode() else f"Deleted event {uid} from {result['calendar']}")


if __name__ == "__main__":
    app()
