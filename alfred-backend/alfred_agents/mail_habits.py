"""Abitudini di posta: Alfred impara quali email leggi e quali scarti.

La soluzione che costa meno: niente webhook né Pub/Sub. Ogni 15 minuti Alfred chiede a Gmail solo le DIFFERENZE
dall'ultima volta (history.list) e conta. Nessun modello linguistico.

Salva solo metadati (mittente, oggetto, lista, quando è arrivata, letta/cestinata/archiviata), mai il testo,
e li tiene 90 giorni.

Usi:
 - il briefing ordina la posta per importanza vera e nasconde i mittenti che ignori sempre (li conta soltanto);
 - Comunicazioni può dirti chi leggi e chi ignori e proporti la disiscrizione (sempre con conferma).
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

log = logging.getLogger(__name__)

BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.modify"
KEEP_MS = 90 * 86_400_000
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

SCHEMA = """
CREATE TABLE IF NOT EXISTS mail_sync (user_id TEXT PRIMARY KEY, history_id TEXT, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS mail_seen (
  user_id TEXT NOT NULL, msg_id TEXT NOT NULL, sender TEXT, name TEXT, list_id TEXT, subject TEXT,
  received INTEGER NOT NULL, read INTEGER NOT NULL DEFAULT 0, read_at INTEGER, trashed INTEGER NOT NULL DEFAULT 0,
  archived INTEGER NOT NULL DEFAULT 0, unsub TEXT, unsub_post INTEGER NOT NULL DEFAULT 0, bootstrap INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, msg_id));
CREATE INDEX IF NOT EXISTS mail_seen_sender ON mail_seen(user_id, sender);
"""


def sender_email(from_header: str | None) -> str:
    m = EMAIL_RE.search(from_header or "")
    return m.group(0).lower() if m else (from_header or "").strip().lower()


def sender_name(from_header: str | None) -> str:
    name = (from_header or "").split("<")[0].strip().strip('"')
    return name or sender_email(from_header)


@dataclass
class SenderStats:
    key: str            # email del mittente (o List-Id per le newsletter)
    name: str
    received: int
    read: int
    read_fast: int      # lette entro 2 ore dall'arrivo
    dropped: int        # cestinate o archiviate SENZA leggerle
    unsub: str | None
    unsub_post: bool

    @property
    def read_rate(self) -> float:
        return self.read / self.received if self.received else 0.0

    @property
    def kind(self) -> str:
        """importante | ignorato | normale (servono abbastanza email per giudicare)."""
        if self.received >= 3 and self.read_rate >= 0.8 and self.read_fast >= max(2, self.read // 2):
            return "importante"
        if self.received >= 4 and self.read_rate <= 0.15 and self.dropped >= 0.5 * self.received:
            return "ignorato"
        return "normale"


class MailHabits:
    def __init__(self, db, google, interval_s: float = 900, clock=time.time):
        self.db = db
        self.google = google
        self.interval_s = interval_s
        self.clock = clock
        self.on_new = None   # async (uid, {id, from, name, subject}) per ogni email NUOVA in arrivo (triggers.py)
        self._task: asyncio.Task | None = None

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    # ------------------------------------------------------------------ ciclo
    def start(self) -> None:
        if self._task is None and self.google is not None and self.google.enabled:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _loop(self) -> None:
        await asyncio.sleep(30)   # lascia partire il server
        while True:
            for uid in await self.users():
                try:
                    await self.sync(uid)
                except Exception as e:  # noqa: BLE001 - un utente con problemi non blocca gli altri
                    log.info("Sincronizzazione posta di %s non riuscita: %s", uid, e)
            await asyncio.sleep(self.interval_s)

    async def users(self) -> list[str]:
        try:
            cur = await self.db.execute("SELECT user_id, scopes FROM google_tokens")
        except Exception:  # noqa: BLE001 - tabella non ancora creata
            return []
        return [r[0] for r in await cur.fetchall() if GMAIL_SCOPE in (r[1] or "").split()]

    # ------------------------------------------------------------------ sincronizzazione
    async def _get(self, uid: str, path: str, params=None) -> dict:
        return (await self.google.auth.request(uid, "GET", f"{BASE}{path}", params=params)).json()

    async def sync(self, uid: str) -> dict[str, int]:
        """Una passata: differenze da history.list. Alla prima volta guarda le ultime email della posta in arrivo."""
        cur = await self.db.execute("SELECT history_id FROM mail_sync WHERE user_id=?", (uid,))
        row = await cur.fetchone()
        if not row or not row[0]:
            return await self._bootstrap(uid)
        counts = {"new": 0, "read": 0, "dropped": 0}
        added: list[str] = []
        marks: list[tuple[str, str]] = []      # (msg_id, read|archived|trashed), applicati dopo aver salvato le nuove
        page, last_history = None, row[0]
        try:
            while True:
                params = [("startHistoryId", row[0]), ("historyTypes", "messageAdded"),
                          ("historyTypes", "labelAdded"), ("historyTypes", "labelRemoved"), ("maxResults", "500")]
                if page:
                    params.append(("pageToken", page))
                data = await self._get(uid, "/history", params)
                last_history = data.get("historyId", last_history)
                for h in data.get("history", []):
                    for a in h.get("messagesAdded", []):
                        labels = set(a["message"].get("labelIds", []))
                        if "INBOX" in labels and not labels & {"SENT", "DRAFT", "SPAM"}:
                            added.append(a["message"]["id"])
                    for r in h.get("labelsRemoved", []):
                        mid, labels = r["message"]["id"], set(r.get("labelIds", []))
                        if "UNREAD" in labels:
                            marks.append((mid, "read"))
                        if "INBOX" in labels and "TRASH" not in set(r["message"].get("labelIds", [])):
                            marks.append((mid, "archived"))
                    for a in h.get("labelsAdded", []):
                        if set(a.get("labelIds", [])) & {"TRASH", "SPAM"}:
                            marks.append((a["message"]["id"], "trashed"))
                page = data.get("nextPageToken")
                if not page:
                    break
        except Exception as e:  # noqa: BLE001
            if "404" in str(e):   # historyId troppo vecchio (server fermo a lungo): si riparte da adesso
                log.info("Storico Gmail di %s scaduto: riparto da adesso", uid)
                await self._save_history(uid, (await self._get(uid, "/profile"))["historyId"])
                return counts
            raise
        for mid in dict.fromkeys(added[-50:]):    # al massimo 50 nuove per passata
            counts["new"] += await self._store_message(uid, mid)
        # arrivata e letta (o cestinata) nello stesso quarto d'ora: prima si salva, poi si segna
        for mid, what in marks:
            counts["dropped" if what != "read" else "read"] += await self._mark(uid, mid, what)
        await self._save_history(uid, last_history)
        await self.db.execute("DELETE FROM mail_seen WHERE user_id=? AND received<?", (uid, self._now() - KEEP_MS))
        await self.db.commit()
        return counts

    async def _bootstrap(self, uid: str) -> dict[str, int]:
        """Prima volta: storico da adesso + le ultime 100 email in arrivo (lette o no) come punto di partenza."""
        hist = (await self._get(uid, "/profile"))["historyId"]
        ids = [m["id"] for m in (await self._get(uid, "/messages", {"q": "in:inbox newer_than:30d",
                                                                     "maxResults": 100})).get("messages", [])]
        sem = asyncio.Semaphore(5)

        async def one(mid):
            async with sem:
                return await self._store_message(uid, mid, bootstrap=True)
        n = sum(await asyncio.gather(*(one(i) for i in ids)))
        await self._save_history(uid, hist)
        await self.db.commit()
        log.info("Abitudini di posta di %s: punto di partenza con %d email", uid, n)
        return {"new": n, "read": 0, "dropped": 0}

    async def _store_message(self, uid: str, mid: str, bootstrap: bool = False) -> int:
        try:
            msg = await self._get(uid, f"/messages/{mid}", [
                ("format", "metadata"), ("metadataHeaders", "From"), ("metadataHeaders", "Subject"),
                ("metadataHeaders", "List-Id"), ("metadataHeaders", "List-Unsubscribe"),
                ("metadataHeaders", "List-Unsubscribe-Post")])
        except Exception:  # noqa: BLE001 - email già cancellata
            return 0
        h = {x["name"].lower(): x["value"] for x in (msg.get("payload") or {}).get("headers", [])}
        labels = set(msg.get("labelIds", []))
        received = int(msg.get("internalDate") or self._now())
        unread = "UNREAD" in labels
        cur = await self.db.execute(
            "INSERT OR IGNORE INTO mail_seen(user_id,msg_id,sender,name,list_id,subject,received,read,read_at,trashed,"
            "archived,unsub,unsub_post,bootstrap) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (uid, mid, sender_email(h.get("from")), sender_name(h.get("from"))[:80],
             (h.get("list-id") or "")[:200] or None, (h.get("subject") or "")[:200], received,
             0 if unread else 1, None if unread or bootstrap else self._now(),
             1 if labels & {"TRASH", "SPAM"} else 0, 0 if "INBOX" in labels else 1,
             (h.get("list-unsubscribe") or "")[:500] or None,
             1 if "one-click" in (h.get("list-unsubscribe-post") or "").lower() else 0, 1 if bootstrap else 0))
        if self.on_new and cur.rowcount and not bootstrap and unread and "INBOX" in labels:
            try:   # le regole «quando arriva un'email…»: non devono mai fermare la sincronizzazione
                await self.on_new(uid, {"id": mid, "from": sender_email(h.get("from")),
                                        "name": sender_name(h.get("from"))[:80], "subject": (h.get("subject") or "")[:200]})
            except Exception:  # noqa: BLE001
                log.exception("Regole sulle email: evento non gestito")
        return 1

    async def _mark(self, uid: str, mid: str, what: str) -> int:
        if what == "read":
            cur = await self.db.execute("UPDATE mail_seen SET read=1, read_at=? WHERE user_id=? AND msg_id=? AND read=0",
                                        (self._now(), uid, mid))
        elif what == "trashed":
            cur = await self.db.execute("UPDATE mail_seen SET trashed=1 WHERE user_id=? AND msg_id=?", (uid, mid))
        else:
            cur = await self.db.execute("UPDATE mail_seen SET archived=1 WHERE user_id=? AND msg_id=?", (uid, mid))
        return cur.rowcount

    async def _save_history(self, uid: str, history_id) -> None:
        await self.db.execute("INSERT INTO mail_sync(user_id,history_id,updated) VALUES(?,?,?) "
                              "ON CONFLICT(user_id) DO UPDATE SET history_id=excluded.history_id, updated=excluded.updated",
                              (uid, str(history_id), self._now()))
        await self.db.commit()

    def _now(self) -> int:
        return int(self.clock() * 1000)

    # ------------------------------------------------------------------ cosa ha imparato
    async def stats(self, uid: str) -> list[SenderStats]:
        cur = await self.db.execute(
            "SELECT sender, max(name), count(*), sum(read), "
            "sum(CASE WHEN read_at IS NOT NULL AND read_at - received <= 7200000 THEN 1 ELSE 0 END), "
            "sum(CASE WHEN read=0 AND (trashed=1 OR archived=1) THEN 1 ELSE 0 END), max(unsub), max(unsub_post) "
            "FROM mail_seen WHERE user_id=? GROUP BY sender", (uid,))
        return [SenderStats(r[0], r[1] or r[0], r[2], r[3] or 0, r[4] or 0, r[5] or 0, r[6], bool(r[7]))
                for r in await cur.fetchall()]

    async def kinds(self, uid: str) -> dict[str, str]:
        """{email mittente: importante|ignorato|normale}"""
        return {s.key: s.kind for s in await self.stats(uid)}

    async def sender(self, uid: str, email: str) -> SenderStats | None:
        return next((s for s in await self.stats(uid) if s.key == email.lower()), None)


# ---------------------------------------------------------------------- disiscrizione
def unsubscribe_targets(header: str | None) -> tuple[str | None, str | None]:
    """(url https, indirizzo mailto) dall'intestazione List-Unsubscribe."""
    https = mailto = None
    for part in re.findall(r"<([^>]+)>", header or ""):
        if part.startswith("https://") and not https:
            https = part
        elif part.lower().startswith("mailto:") and not mailto:
            mailto = part[7:]
    return https, mailto


def public_https(url: str) -> bool:
    """Il server fa la richiesta di disiscrizione: solo https verso indirizzi pubblici (niente rete interna)."""
    try:
        u = urlparse(url)
        if u.scheme != "https" or not u.hostname:
            return False
        for info in socket.getaddrinfo(u.hostname, 443, proto=socket.IPPROTO_TCP):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except (OSError, ValueError):
        return False


async def unsubscribe(http, gmail, uid: str, stats: SenderStats) -> dict[str, Any]:
    """Disiscrizione standard (RFC 8058 one-click, altrimenti email al mailto della lista)."""
    https, mailto = unsubscribe_targets(stats.unsub)
    if https and stats.unsub_post and await asyncio.to_thread(public_https, https):
        r = await http.post(https, data={"List-Unsubscribe": "One-Click"}, timeout=15, follow_redirects=False)
        if r.status_code < 400:
            return {"status": "done", "message": f"Disiscritto da {stats.name}"}
    if mailto:
        addr = mailto.split("?")[0]
        subject = "unsubscribe"
        m = re.search(r"subject=([^&]+)", mailto, re.I)
        if m:
            from urllib.parse import unquote
            subject = unquote(m.group(1))[:100]
        draft = await gmail.create_draft(uid, addr, subject, "unsubscribe")
        await gmail.send_draft(uid, draft["id"])
        return {"status": "done", "message": f"Richiesta di disiscrizione inviata a {stats.name}"}
    if https:
        return {"status": "failed", "message": f"{stats.name}: serve aprire il link di disiscrizione: {https}"}
    return {"status": "failed", "message": f"{stats.name} non indica come disiscriversi"}
