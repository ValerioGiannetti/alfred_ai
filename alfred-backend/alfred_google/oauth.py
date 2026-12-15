"""OAuth 2.0 di Google, lato server (client "Applicazione web"), con PKCE e token cifrati.

Flusso:
  1. l'app manda `google.connect` → il server crea `state` + PKCE e risponde con l'URL di consenso Google;
  2. l'app apre l'URL nel browser; dopo il consenso Google rimanda a PUBLIC_BASE_URL/oauth/google/callback;
  3. il server scambia il codice, salva il refresh token CIFRATO (Fernet, chiave ALFRED_SECRET_KEY) e avvisa l'app.

Il refresh token non lascia mai il server; l'app non vede nessuna credenziale Google.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken

log = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.modify"   # leggere, bozze e invio (niente cancellazione definitiva)
# solo i file creati da Alfred (la cartella dei backup cifrati), mai il resto del Drive: alfred_google/drive.py
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"
# lettura di Drive: Alfred legge SOLO le cartelle "Alfred/Biblioteca" e "Alfred/Da analizzare" (drive_docs.py),
# dove l'utente mette apposta i documenti da dare agli esperti. Mai il resto del Drive.
DRIVE_READ_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
SCOPES = ["openid", "email", CALENDAR_SCOPE, GMAIL_SCOPE, DRIVE_SCOPE, DRIVE_READ_SCOPE]

STATE_TTL_S = 600


class GoogleNotConnected(Exception):
    """L'utente non ha collegato Google, o l'accesso è scaduto/revocato."""


@dataclass
class GoogleConfig:
    client_id: str | None = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID") or None)
    client_secret: str | None = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_SECRET") or None)
    public_base_url: str | None = field(default_factory=lambda: os.getenv("PUBLIC_BASE_URL") or None)
    secret_key: str | None = field(default_factory=lambda: os.getenv("ALFRED_SECRET_KEY") or None)

    @property
    def enabled(self) -> bool:
        return bool(self.client_id and self.client_secret and self.public_base_url and self.secret_key)

    @property
    def redirect_uri(self) -> str:
        return (self.public_base_url or "").rstrip("/") + "/oauth/google/callback"

    def missing(self) -> list[str]:
        return [n for n, v in (("GOOGLE_CLIENT_ID", self.client_id), ("GOOGLE_CLIENT_SECRET", self.client_secret),
                               ("PUBLIC_BASE_URL", self.public_base_url), ("ALFRED_SECRET_KEY", self.secret_key)) if not v]


def new_secret_key() -> str:
    return Fernet.generate_key().decode()


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class GoogleAuth:
    def __init__(self, cfg: GoogleConfig, db, http: httpx.AsyncClient | None = None, clock=time.time):
        """`db`: connessione aiosqlite (la stessa dello Store)."""
        self.cfg = cfg
        self.db = db
        self.http = http or httpx.AsyncClient(timeout=15)
        self.clock = clock
        self._fernet = Fernet(cfg.secret_key.encode()) if cfg.secret_key else None
        self._states: dict[str, tuple[str, str, float]] = {}    # state → (user_id, verifier, scadenza)
        self._access: dict[str, tuple[str, float]] = {}         # user_id → (access token, scadenza)

    async def setup(self) -> None:
        await self.db.execute("CREATE TABLE IF NOT EXISTS google_tokens (user_id TEXT PRIMARY KEY, email TEXT, "
                              "refresh_enc TEXT NOT NULL, scopes TEXT, updated INTEGER)")
        await self.db.commit()

    # ---------------- consenso ----------------
    def start(self, user_id: str) -> str:
        if not self.cfg.enabled:
            raise GoogleNotConnected("Google non configurato sul server: mancano " + ", ".join(self.cfg.missing()))
        now = self.clock()
        self._states = {k: v for k, v in self._states.items() if v[2] > now}
        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(64)
        self._states[state] = (user_id, verifier, now + STATE_TTL_S)
        params = {
            "client_id": self.cfg.client_id, "redirect_uri": self.cfg.redirect_uri, "response_type": "code",
            "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent",
            "include_granted_scopes": "true", "state": state,
            "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256",
        }
        return f"{AUTH_URL}?{urlencode(params)}"

    async def finish(self, state: str, code: str) -> tuple[str, str | None, list[str]]:
        """Scambia il codice. Restituisce (user_id, email, permessi mancanti)."""
        entry = self._states.pop(state, None)
        if entry is None or entry[2] < self.clock():
            raise GoogleNotConnected("Richiesta scaduta o già usata: riprova dall'app")
        user_id, verifier, _ = entry
        r = await self.http.post(TOKEN_URL, data={
            "code": code, "client_id": self.cfg.client_id, "client_secret": self.cfg.client_secret,
            "redirect_uri": self.cfg.redirect_uri, "grant_type": "authorization_code", "code_verifier": verifier})
        if r.status_code != 200:
            log.warning("Google token exchange: %s %s", r.status_code, r.text[:200])
            raise GoogleNotConnected("Google ha rifiutato il collegamento")
        tok = r.json()
        refresh = tok.get("refresh_token")
        if not refresh:
            raise GoogleNotConnected("Google non ha restituito un accesso permanente: scollega Alfred dal tuo "
                                     "account Google (myaccount.google.com → Sicurezza) e riprova")
        granted = set(str(tok.get("scope", "")).split())
        missing = [s for s in (CALENDAR_SCOPE, GMAIL_SCOPE) if s not in granted]
        email = None
        try:
            u = await self.http.get(USERINFO_URL, headers={"Authorization": f"Bearer {tok['access_token']}"})
            email = u.json().get("email") if u.status_code == 200 else None
        except Exception:
            pass
        await self.db.execute(
            "INSERT INTO google_tokens(user_id,email,refresh_enc,scopes,updated) VALUES(?,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET email=excluded.email, refresh_enc=excluded.refresh_enc, "
            "scopes=excluded.scopes, updated=excluded.updated",
            (user_id, email, self._fernet.encrypt(refresh.encode()).decode(), " ".join(sorted(granted)),
             int(self.clock())))
        await self.db.commit()
        self._access[user_id] = (tok["access_token"], self.clock() + int(tok.get("expires_in", 3600)) - 60)
        log.info("Google collegato per %s (%s)", user_id, email)
        return user_id, email, missing

    # ---------------- stato ----------------
    async def _row(self, user_id: str):
        cur = await self.db.execute("SELECT email, refresh_enc, scopes FROM google_tokens WHERE user_id=?", (user_id,))
        return await cur.fetchone()

    async def status(self, user_id: str) -> dict[str, Any]:
        if not self.cfg.enabled:
            return {"configured": False, "connected": False}
        row = await self._row(user_id)
        if not row:
            return {"configured": True, "connected": False}
        scopes = set((row[2] or "").split())
        return {"configured": True, "connected": True, "email": row[0],
                "calendar": CALENDAR_SCOPE in scopes, "gmail": GMAIL_SCOPE in scopes,
                "drive": DRIVE_READ_SCOPE in scopes, "driveBackup": DRIVE_SCOPE in scopes}

    async def has_scope(self, user_id: str, scope: str) -> bool:
        row = await self._row(user_id)
        return bool(row) and scope in (row[2] or "").split()

    async def disconnect(self, user_id: str) -> None:
        row = await self._row(user_id)
        self._access.pop(user_id, None)
        if row:
            try:
                await self.http.post(REVOKE_URL, data={"token": self._decrypt(row[1])})
            except Exception:
                log.warning("Revoca Google non riuscita (il token viene comunque cancellato)")
        await self.db.execute("DELETE FROM google_tokens WHERE user_id=?", (user_id,))
        await self.db.commit()

    def _decrypt(self, enc: str) -> str:
        try:
            return self._fernet.decrypt(enc.encode()).decode()
        except InvalidToken as e:
            raise GoogleNotConnected("Chiave ALFRED_SECRET_KEY cambiata: ricollega Google") from e

    # ---------------- token di accesso ----------------
    async def access_token(self, user_id: str) -> str:
        cached = self._access.get(user_id)
        if cached and cached[1] > self.clock():
            return cached[0]
        if not self.cfg.enabled:
            raise GoogleNotConnected("Google non configurato sul server")
        row = await self._row(user_id)
        if not row:
            raise GoogleNotConnected("Account Google non collegato")
        r = await self.http.post(TOKEN_URL, data={
            "client_id": self.cfg.client_id, "client_secret": self.cfg.client_secret,
            "refresh_token": self._decrypt(row[1]), "grant_type": "refresh_token"})
        if r.status_code in (400, 401):
            err = r.json().get("error") if r.headers.get("content-type", "").startswith("application/json") else ""
            if err == "invalid_grant":  # revocato dall'utente o scaduto (app OAuth in "Testing": 7 giorni)
                await self.db.execute("DELETE FROM google_tokens WHERE user_id=?", (user_id,))
                await self.db.commit()
                raise GoogleNotConnected("Accesso Google scaduto o revocato: ricollega l'account dalle impostazioni")
        r.raise_for_status()
        tok = r.json()
        self._access[user_id] = (tok["access_token"], self.clock() + int(tok.get("expires_in", 3600)) - 60)
        return tok["access_token"]

    async def request(self, user_id: str, method: str, url: str, **kw) -> httpx.Response:
        """Chiamata alle API Google con rinnovo automatico del token (un nuovo tentativo dopo un 401)."""
        extra_headers = kw.pop("headers", {})
        for attempt in (1, 2):
            token = await self.access_token(user_id)
            headers = {**extra_headers, "Authorization": f"Bearer {token}"}
            r = await self.http.request(method, url, headers=headers, **kw)
            if r.status_code == 401 and attempt == 1:
                self._access.pop(user_id, None)
                continue
            if r.status_code == 403 and "insufficient" in r.text.lower():
                raise GoogleNotConnected("Permessi Google insufficienti: ricollega l'account e accetta tutti i permessi")
            r.raise_for_status()
            return r
        raise GoogleNotConnected("Accesso Google non valido")

    async def aclose(self) -> None:
        await self.http.aclose()
