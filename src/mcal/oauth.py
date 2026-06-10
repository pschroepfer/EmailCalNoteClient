"""Google OAuth 2.0 desktop (loopback) flow with PKCE.

OAuth client credentials are never hardcoded. They are resolved from
(highest precedence first):

1. The [oauth] section in config.toml:
       [oauth]
       google_client_id = "..."
       google_client_secret = "..."
2. Environment variables MCAL_GOOGLE_CLIENT_ID / MCAL_GOOGLE_CLIENT_SECRET,
   loaded from a .env file in the config dir (~/.config/mcal/.env) or the
   current directory (see .env.example).
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import os
import secrets as pysecrets
import threading
import time
import urllib.parse
import webbrowser

import requests
from dotenv import load_dotenv

from . import secrets as secret_store
from .config import CONFIG_DIR, Account, get_oauth_override

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/auth"
TOKEN_ENDPOINT = "https://www.googleapis.com/oauth2/v3/token"
SCOPES = "https://mail.google.com/ https://www.googleapis.com/auth/calendar"


class OAuthError(Exception):
    pass


def _client_creds() -> tuple[str, str]:
    load_dotenv(CONFIG_DIR / ".env")
    load_dotenv()  # .env in the current directory (does not override existing vars)
    override = get_oauth_override()
    client_id = override.get("google_client_id") or os.environ.get("MCAL_GOOGLE_CLIENT_ID")
    client_secret = override.get("google_client_secret") or os.environ.get("MCAL_GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise OAuthError(
            "Google OAuth client credentials not configured.\n"
            "Set MCAL_GOOGLE_CLIENT_ID and MCAL_GOOGLE_CLIENT_SECRET in a .env file "
            f"(in {CONFIG_DIR} or the working directory) or in the [oauth] section of "
            f"{CONFIG_DIR / 'config.toml'}. See .env.example for details."
        )
    return client_id, client_secret


class _CallbackHandler(http.server.BaseHTTPRequestHandler):
    code: str | None = None
    error: str | None = None

    def do_GET(self):  # noqa: N802
        params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        cls = type(self)
        if "code" in params:
            cls.code = params["code"][0]
            body = b"<html><body><h2>mcal: authorization complete.</h2>You can close this tab.</body></html>"
        else:
            cls.error = params.get("error", ["unknown error"])[0]
            body = b"<html><body><h2>mcal: authorization failed.</h2></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence request logging
        pass


def authorize_interactive(email: str) -> dict:
    """Run the browser-based authorization flow and persist tokens. Returns the token dict."""
    client_id, client_secret = _client_creds()

    verifier = pysecrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()

    _CallbackHandler.code = None
    _CallbackHandler.error = None
    server = http.server.HTTPServer(("127.0.0.1", 0), _CallbackHandler)
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/"

    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "login_hint": email,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    url = f"{AUTH_ENDPOINT}?{urllib.parse.urlencode(params)}"

    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    print(f"Opening browser for Google sign-in ({email})...")
    print(f"If the browser does not open, visit:\n  {url}")
    webbrowser.open(url)
    thread.join(timeout=300)
    server.server_close()

    if _CallbackHandler.error:
        raise OAuthError(f"Authorization failed: {_CallbackHandler.error}")
    if not _CallbackHandler.code:
        raise OAuthError("Timed out waiting for authorization (5 minutes).")

    resp = requests.post(
        TOKEN_ENDPOINT,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "code": _CallbackHandler.code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        },
        timeout=30,
    )
    if resp.status_code != 200:
        raise OAuthError(f"Token exchange failed ({resp.status_code}): {resp.text}")
    token = resp.json()
    if "refresh_token" not in token:
        raise OAuthError("Google did not return a refresh token; try removing prior app access at myaccount.google.com/permissions and re-adding.")
    token["expires_at"] = time.time() + token.get("expires_in", 3600) - 60
    secret_store.set_token(email, token)
    return token


def _refresh(email: str, token: dict) -> dict:
    client_id, client_secret = _client_creds()
    resp = requests.post(
        TOKEN_ENDPOINT,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": token["refresh_token"],
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    if resp.status_code != 200:
        raise OAuthError(
            f"Token refresh failed ({resp.status_code}): {resp.text}\n"
            f"Re-authenticate with: mcal account add {email}"
        )
    fresh = resp.json()
    token = {**token, **fresh}
    token["expires_at"] = time.time() + fresh.get("expires_in", 3600) - 60
    secret_store.set_token(email, token)
    return token


def get_access_token(account: Account) -> str:
    """Return a valid access token for the account, refreshing if expired."""
    token = secret_store.get_token(account.email)
    if not token:
        raise OAuthError(f"No OAuth tokens for {account.email}. Run: mcal account add {account.email}")
    if time.time() >= token.get("expires_at", 0):
        token = _refresh(account.email, token)
    return token["access_token"]
