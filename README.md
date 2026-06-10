# mcal — headless email + calendar CLI

A thin, headless email and calendar client for the terminal, built for AI workflows.
Speaks the same open protocols desktop clients (Thunderbird, Apple Mail) use —
**IMAP/SMTP** for mail and **CalDAV** for calendars — so there is no Google Cloud
project to register and no proprietary REST API to wrangle.

- **Gmail / Google Workspace** — OAuth 2.0 desktop flow (browser pops open once).
  Tokens are refreshed automatically and stored in the macOS Keychain. The OAuth
  client credentials are supplied via a `.env` file (never committed; see below).
- **iCloud** — app-specific password (create one at <https://account.apple.com>),
  used for IMAP, SMTP, and CalDAV.
- **Anything else** — generic IMAP/SMTP/CalDAV with username + password.

## Install

```bash
uv tool install .          # or: pip install .
# for development:
uv sync && uv run mcal --help
```

Then set up the Google OAuth client credentials (only needed for Gmail accounts):

```bash
cp .env.example .env       # then fill in the two values
mkdir -p ~/.config/mcal && cp .env ~/.config/mcal/.env   # optional: works from any directory
```

You can use a public well-known desktop client (e.g. Thunderbird's, published in
[Mozilla's open source](https://searchfox.org/comm-central/source/mailnews/base/src/OAuth2Providers.sys.mjs))
or register your own free OAuth desktop client in the Google Cloud console.
The `.env` file is gitignored, so nothing sensitive lands in your repo.

## Quick start

```bash
# Add accounts (interactive; Gmail opens a browser, iCloud prompts for app password)
mcal account add you@gmail.com
mcal account add you@icloud.com
mcal account list
mcal account set-default you@gmail.com

# Mail
mcal mail list                          # newest 20 in INBOX
mcal mail list --unread -n 50
mcal mail folders
mcal mail search "invoice"
mcal mail read 4321                     # UID from `mail list`
mcal mail send --to a@b.com --subject "Hi" --body "Hello there"
echo "body from stdin" | mcal mail send --to a@b.com -s "Hi"
mcal mail move 4321 --to-folder Archive
mcal mail flag seen 4321
mcal mail delete 4321 -y

# Calendar
mcal cal calendars
mcal cal agenda                         # next 7 days
mcal cal agenda --from 2026-06-15 --to 2026-06-22
mcal cal create -t "Dentist" --start "2026-06-12 14:00" --end "2026-06-12 15:00"
mcal cal edit <UID> --title "Dentist (moved)" --start "2026-06-13 10:00"
mcal cal delete <UID> -y

# Multiple accounts: -a / --account on any command (substring match works)
mcal mail list -a icloud

# JSON output for scripts/AI agents (flag goes before the subcommand)
mcal --json mail list --unread
mcal --json cal agenda
```

## Configuration

Non-secret config lives in `~/.config/mcal/config.toml` (override the directory with
`MCAL_CONFIG_DIR`). Secrets (passwords, OAuth tokens) live in the OS keychain.

Google OAuth client credentials are resolved in this order:

1. `[oauth]` section in `config.toml`:

```toml
[oauth]
google_client_id = "your-client-id.apps.googleusercontent.com"
google_client_secret = "your-secret"
```

2. `MCAL_GOOGLE_CLIENT_ID` / `MCAL_GOOGLE_CLIENT_SECRET` environment variables,
   loaded from `~/.config/mcal/.env` or a `.env` in the current directory.

## AI agent skill

[skills/mcal/SKILL.md](skills/mcal/SKILL.md) teaches AI agents how to drive this CLI
(JSON mode, stable IDs, command recipes, error handling) without trial and error.
It follows the cross-vendor `SKILL.md` convention (YAML frontmatter + markdown) and
is symlinked into `.cursor/skills/` and `.claude/skills/` so Cursor, Claude Code,
and any other SKILL.md-compatible runner discover it automatically. For other
infrastructures, point them at (or copy) the `skills/mcal/` directory.

## Notes

- **Gmail**: the OAuth scopes requested are `https://mail.google.com/` (IMAP/SMTP)
  and `https://www.googleapis.com/auth/calendar` (CalDAV).
- **iCloud**: regular Apple ID passwords do not work over IMAP/CalDAV; you must use
  an app-specific password (requires two-factor authentication on the Apple ID).
- **Stable IDs**: mail commands address messages by IMAP UID within a folder;
  calendar commands address events by iCalendar UID. Both appear in `--json` output,
  so downstream automation can act on items reliably.
