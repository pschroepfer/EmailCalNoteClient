---
name: mcal
description: Read, search, and send email and manage calendar events from the terminal using the mcal CLI (IMAP/SMTP/CalDAV for Gmail, iCloud, and generic accounts). Use when asked to check email, triage an inbox, send or reply to mail, search messages, check a schedule or agenda, or create, edit, or delete calendar events.
---

# mcal: headless email + calendar CLI

## Rules

1. Always use `--json`, placed BEFORE the subcommand: `mcal --json mail list`. Output is a JSON array/object; errors are `{"status": "error", "message": "..."}` with exit code 1.
2. Run `mcal` directly if on PATH; otherwise `uv run mcal` from the project root.
3. Never re-authenticate or modify accounts unless a command fails with an auth error.
4. Mutating commands (`mail delete`, `cal delete`) skip confirmation in `--json` mode; pass `-y` anyway when not using `--json`.

## IDs (how to reference items)

- **Email**: `uid` + folder. UIDs are only unique within a folder — always pass the same `-f <folder>` you listed with (default `INBOX`).
- **Calendar event**: `uid` (iCalendar UID), globally unique.

## Accounts

- Default account is used unless `-a <substring>` is given (substring of the email works: `-a icloud`).
- `mcal --json account list` shows configured accounts and which is default.

## Mail commands

```bash
mcal --json mail list                          # newest 20 in INBOX
mcal --json mail list --unread -n 50 -f INBOX -a icloud
mcal --json mail folders                       # folder names (for -f / move)
mcal --json mail search "invoice" -n 10        # text search, headers + body
mcal --json mail read <uid> -f INBOX           # full body; does NOT mark read
mcal --json mail read <uid> --mark-seen        # mark read while reading
mcal --json mail send --to a@b.com --subject "Subj" --body "Text"
mcal --json mail send --to a@b.com --to c@d.com -s "Subj" --cc e@f.com --attach ./file.pdf -b "Text"
echo "long body" | mcal --json mail send --to a@b.com -s "Subj"   # body via stdin
mcal --json mail move <uid> --to-folder Archive -f INBOX
mcal --json mail flag seen <uid>               # flags: seen | flagged | answered | draft
mcal --json mail flag flagged <uid> --off      # clear a flag
mcal --json mail delete <uid> -f INBOX
```

List/search items: `{uid, folder, date, from, to, subject, unread, flagged}`. `read` adds `cc, reply_to, attachments, body`.

## Calendar commands

```bash
mcal --json cal calendars                      # calendar names (for -c)
mcal --json cal agenda                         # next 7 days
mcal --json cal agenda --from 2026-06-15 --to 2026-06-22 -c Personal
mcal --json cal create -t "Title" --start "2026-06-12 14:00" --end "2026-06-12 15:00" -l "Location" -d "Description"
mcal --json cal create -t "Title" --start 2026-06-15 --all-day
mcal --json cal edit <uid> --title "New" --start "2026-06-13 10:00"   # only pass fields to change
mcal --json cal delete <uid>
```

- Dates accept `YYYY-MM-DD`, `YYYY-MM-DD HH:MM`, and natural forms like `"tomorrow 9am"`. Naive times are local time.
- `create` defaults: end = start + 1 hour; first calendar if `-c` omitted.
- Event items: `{uid, calendar, title, start, end, all_day, location, description, url}`.

## Common workflows

**Inbox triage**: `mail list --unread` → `mail read <uid>` for items needing detail → act (`flag seen`, `move`, `delete`, or `send` a reply with subject `"Re: <original subject>"`).

**Reply**: there is no reply command; use `mail send` with the original sender as `--to` and `Re:` subject.

**Schedule check across accounts**: run `cal agenda` once per account with `-a`.

## Errors

- `No OAuth tokens` / `Token refresh failed` / `No stored password` → tell the user to run `mcal account add <email>` interactively (requires browser or password prompt; do not attempt it yourself).
- `No accounts configured` → user must run `mcal account add` first.
- Calendar/folder not found errors list valid names — pick from those and retry once.
