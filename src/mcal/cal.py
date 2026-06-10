"""CalDAV calendar operations (iCloud, Google, generic servers)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import caldav
import niquests.auth
from caldav.lib.error import NotFoundError

from . import oauth
from . import secrets as secret_store
from .config import Account


class CalendarError(Exception):
    pass


class _BearerAuth(niquests.auth.AuthBase):
    def __init__(self, token: str):
        self.token = token

    def __call__(self, r):
        r.headers["Authorization"] = f"Bearer {self.token}"
        return r


def _client(account: Account) -> caldav.DAVClient:
    if not account.caldav_url:
        raise CalendarError(f"No CalDAV URL configured for {account.email}")
    # Allow plain-http for local/self-hosted servers (caldav rejects it by default)
    require_tls = not account.caldav_url.startswith("http://")
    if account.auth == "oauth":
        token = oauth.get_access_token(account)
        return caldav.DAVClient(url=account.caldav_url, auth=_BearerAuth(token), require_tls=require_tls)
    pw = secret_store.get_password(account.email)
    if not pw:
        raise CalendarError(f"No stored password for {account.email}. Run: mcal account add {account.email}")
    return caldav.DAVClient(
        url=account.caldav_url, username=account.login_user, password=pw, require_tls=require_tls
    )


def _calendars(account: Account) -> list[caldav.Calendar]:
    client = _client(account)
    try:
        cals = client.principal().calendars()
    except Exception as exc:
        raise CalendarError(f"CalDAV discovery failed for {account.email}: {exc}") from exc
    if not cals:
        raise CalendarError(f"No calendars found for {account.email}")
    return cals


def _pick_calendar(account: Account, name: str | None) -> caldav.Calendar:
    cals = _calendars(account)
    if name is None:
        return cals[0]
    by_name = {str(c.name or ""): c for c in cals}
    if name in by_name:
        return by_name[name]
    matches = [n for n in by_name if name.lower() in n.lower()]
    if len(matches) == 1:
        return by_name[matches[0]]
    raise CalendarError(f"Calendar '{name}' not found. Available: {', '.join(by_name)}")


def _as_local(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt


def _event_dicts(cal_name: str, event: caldav.Event) -> list[dict]:
    out = []
    for comp in event.icalendar_instance.walk("VEVENT"):
        dtstart = comp.get("DTSTART")
        dtend = comp.get("DTEND")
        start = dtstart.dt if dtstart else None
        end = dtend.dt if dtend else None
        all_day = isinstance(start, date) and not isinstance(start, datetime)
        out.append(
            {
                "uid": str(comp.get("UID", "")),
                "calendar": cal_name,
                "title": str(comp.get("SUMMARY", "")),
                "start": start.isoformat() if start else None,
                "end": end.isoformat() if end else None,
                "all_day": all_day,
                "location": str(comp.get("LOCATION", "")) or None,
                "description": str(comp.get("DESCRIPTION", "")) or None,
                "url": str(event.url) if event.url else None,
            }
        )
    return out


def list_calendars(account: Account) -> list[dict]:
    return [{"name": str(c.name or ""), "url": str(c.url)} for c in _calendars(account)]


def agenda(account: Account, start: datetime, end: datetime, calendar_name: str | None = None) -> list[dict]:
    start, end = _as_local(start), _as_local(end)
    if calendar_name is not None:
        cals = [_pick_calendar(account, calendar_name)]
    else:
        cals = _calendars(account)
    events: list[dict] = []
    for cal in cals:
        try:
            found = cal.search(start=start, end=end, event=True, expand=True)
        except Exception:
            # Some servers reject expand on recurrence-free calendars; retry plain
            found = cal.search(start=start, end=end, event=True)
        for ev in found:
            events.extend(_event_dicts(str(cal.name or ""), ev))
    events.sort(key=lambda e: (e["start"] or "", e["title"]))
    return events


def create_event(
    account: Account,
    title: str,
    start: datetime,
    end: datetime | None = None,
    calendar_name: str | None = None,
    location: str | None = None,
    description: str | None = None,
    all_day: bool = False,
) -> dict:
    cal = _pick_calendar(account, calendar_name)
    if all_day:
        dtstart: date | datetime = start.date()
        dtend: date | datetime = (end.date() if end else start.date()) + timedelta(days=1)
    else:
        dtstart = _as_local(start)
        dtend = _as_local(end) if end else dtstart + timedelta(hours=1)
    kwargs: dict = {"summary": title, "dtstart": dtstart, "dtend": dtend}
    if location:
        kwargs["location"] = location
    if description:
        kwargs["description"] = description
    event = cal.save_event(**kwargs)
    return _event_dicts(str(cal.name or ""), event)[0]


def _find_event(account: Account, uid: str, calendar_name: str | None) -> tuple[caldav.Calendar, caldav.Event]:
    cals = [_pick_calendar(account, calendar_name)] if calendar_name else _calendars(account)
    for cal in cals:
        try:
            return cal, cal.event_by_uid(uid)
        except NotFoundError:
            continue
        except Exception:
            continue
    raise CalendarError(f"No event with UID {uid}")


def delete_event(account: Account, uid: str, calendar_name: str | None = None) -> dict:
    cal, event = _find_event(account, uid, calendar_name)
    event.delete()
    return {"status": "deleted", "uid": uid, "calendar": str(cal.name or "")}


def edit_event(
    account: Account,
    uid: str,
    calendar_name: str | None = None,
    title: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    location: str | None = None,
    description: str | None = None,
) -> dict:
    cal, event = _find_event(account, uid, calendar_name)
    comp = event.icalendar_component
    if title is not None:
        comp.pop("SUMMARY", None)
        comp.add("SUMMARY", title)
    if start is not None:
        comp.pop("DTSTART", None)
        comp.add("DTSTART", _as_local(start))
    if end is not None:
        comp.pop("DTEND", None)
        comp.add("DTEND", _as_local(end))
    if location is not None:
        comp.pop("LOCATION", None)
        if location:
            comp.add("LOCATION", location)
    if description is not None:
        comp.pop("DESCRIPTION", None)
        if description:
            comp.add("DESCRIPTION", description)
    event.save()
    return _event_dicts(str(cal.name or ""), event)[0]
