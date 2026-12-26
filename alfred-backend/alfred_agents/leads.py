"""Clienti potenziali (lead): trovarli, capire chi ha bisogno di te, seguirli fino al «sì» o al «no».

Come funziona:
- `trova_lead(cosa, dove, offerta)`: una ricerca su Google Places (stessa chiave del concierge) dà attività con
  nome, indirizzo, telefono, sito, valutazione e recensioni; poi `analyze_site` guarda la home del loro sito
  (https, versione per telefono, prenotazione online, negozio online, anno del copyright, email e pagina contatti)
  e `score` dà un punteggio 0-100 su quanto hanno bisogno di quello che vendi (`OFFERS`), con i motivi;
- elenco con stati (nuovo → da contattare → contattato → ha risposto → cliente / scartato), note, data di richiamo;
- «non contattare»: chi dice no finisce nella lista nera (sito, email, id di Google) e non torna più;
- email SOLO con una base lecita (ha chiesto informazioni, è già cliente, risponde a un suo messaggio): in Italia
  le email promozionali a freddo senza consenso sono vietate (art. 130 Codice privacy), anche verso indirizzi
  pubblici. A freddo Alfred prepara telefonata, messaggio LinkedIn o testo per il modulo contatti. Ogni email passa
  dalla card di conferma, una per volta, e il tipo «lead.email» non si può autorizzare in modo permanente;
- risposte: quando un lead contattato scrive (mail_habits, solo mittente e oggetto), lo stato diventa «ha risposto»
  e arriva un avviso; dopo 7 giorni senza risposta Alfred propone UN solo richiamo;
- i lead mai contattati (nuovi o scartati) si cancellano dopo 30 giorni: i dati di Google non si tengono a vita.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Literal
from urllib.parse import urljoin, urlparse

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, place_id TEXT, name TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '',
  website TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '', contact_url TEXT NOT NULL DEFAULT '',
  rating REAL, reviews INTEGER, offer TEXT NOT NULL DEFAULT 'altro', score INTEGER NOT NULL DEFAULT 0,
  reasons TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'nuovo', notes TEXT NOT NULL DEFAULT '',
  query TEXT NOT NULL DEFAULT '', next_at INTEGER, contacted_at INTEGER, channel TEXT NOT NULL DEFAULT '',
  replied_at INTEGER, followup_proposed INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL,
  updated INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS leads_u ON leads(user_id, status);
CREATE TABLE IF NOT EXISTS lead_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER NOT NULL, ts INTEGER NOT NULL, kind TEXT NOT NULL,
  text TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS lead_blocklist (
  user_id TEXT NOT NULL, key TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL,
  PRIMARY KEY (user_id, key));
"""
STATUSES = ("nuovo", "da_contattare", "contattato", "risposto", "cliente", "scartato")
STATUS_LABEL = {"nuovo": "nuovo", "da_contattare": "da contattare", "contattato": "contattato",
                "risposto": "ha risposto", "cliente": "cliente", "scartato": "scartato"}
CHANNELS = ("email", "telefono", "linkedin", "modulo", "di_persona", "altro")
LAWFUL = {"ha_chiesto_informazioni": "ti ha chiesto informazioni", "cliente": "è già tuo cliente",
          "risposta": "risponde a un suo messaggio"}
KEEP_UNTOUCHED_DAYS = 30
FOLLOWUP_DAYS = 7
MAX_RESULTS = 20
FREE_MAIL = {"gmail.com", "googlemail.com", "libero.it", "hotmail.com", "hotmail.it", "outlook.com", "outlook.it",
             "live.com", "live.it", "yahoo.com", "yahoo.it", "icloud.com", "me.com", "virgilio.it", "tiscali.it",
             "alice.it", "tim.it", "fastwebnet.it", "aruba.it", "pec.it", "legalmail.it"}
GENERIC_LOCAL = ("info", "contatti", "contact", "contacts", "hello", "ciao", "booking", "prenotazioni", "ordini",
                 "commerciale", "sales", "segreteria", "amministrazione", "office", "studio", "staff", "eventi")
SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELDS = ("places.id,places.displayName,places.formattedAddress,places.nationalPhoneNumber,places.websiteUri,"
          "places.rating,places.userRatingCount,places.primaryTypeDisplayName,places.businessStatus")

# offerta → cosa cerca nei siti (peso dei segnali). «altro» guarda solo il sito in generale.
OFFERS = {
    "sito": "sito web nuovo o rifatto",
    "prenotazioni": "prenotazioni o appuntamenti online",
    "ecommerce": "negozio online",
    "automazione": "automazioni e intelligenza artificiale (risposte ai clienti, preventivi, gestionali)",
    "app": "app per i clienti",
    "altro": "altro",
}
WEIGHTS = {
    "sito": {"no_site": 45, "unreachable": 35, "outdated": 20, "no_https": 15, "no_mobile": 15, "slow": 10},
    "prenotazioni": {"no_booking": 40, "no_site": 25, "busy": 15, "no_mobile": 10, "outdated": 10},
    "ecommerce": {"no_shop": 40, "no_site": 25, "outdated": 15, "no_mobile": 10, "busy": 10},
    "automazione": {"busy": 30, "no_booking": 15, "outdated": 15, "no_site": 15, "no_mobile": 10, "low_rating": 15},
    "app": {"busy": 35, "no_booking": 15, "no_mobile": 15, "outdated": 15, "no_site": 10},
    "altro": {"no_site": 25, "unreachable": 20, "outdated": 20, "no_https": 10, "no_mobile": 15, "busy": 10},
}
REASON = {"no_site": "non ha un sito", "unreachable": "il sito non risponde", "outdated": "sito fermo al {year}",
          "no_https": "sito senza https (il browser lo segna «non sicuro»)",
          "no_mobile": "sito non adatto ai telefoni", "slow": "sito lento ({ms} ms)",
          "no_booking": "niente prenotazione online", "no_shop": "niente negozio online",
          "busy": "molto frequentato ({reviews} recensioni)", "low_rating": "valutazione bassa ({rating})"}
RX_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
RX_YEAR = re.compile(r"(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?((?:19|20)\d{2})", re.IGNORECASE)
BOOKING = re.compile(r"prenot|booking|thefork|quandoo|opentable|appuntament|calendly|reserv|fresha|treatwell"
                     r"|uala|prenotazion", re.IGNORECASE)
SHOP = re.compile(r"carrello|aggiungi al carrello|add to cart|woocommerce|shopify|/shop|negozio online|checkout"
                  r"|prestashop|magento", re.IGNORECASE)
CONTACT_LINK = re.compile(r"""href=["']([^"']*(?:contatt|contact|dove-siamo|chi-siamo)[^"']*)["']""", re.IGNORECASE)


def _local(ms: int) -> datetime:
    """Ora di casa (ALFRED_TZ), non quella del server."""
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(ms / 1000, ZoneInfo(os.getenv("ALFRED_TZ", "Europe/Rome")))


def domain(url_or_email: str) -> str:
    s = (url_or_email or "").strip().lower()
    if "@" in s and "/" not in s:
        d = s.rsplit("@", 1)[1]
    else:
        d = urlparse(s if "//" in s else "//" + s).hostname or ""
    return d.removeprefix("www.")


def pick_email(emails: list[str], site: str) -> str:
    """L'indirizzo dell'attività: prima quelli generici (info@, contatti@…) dello stesso dominio del sito."""
    site_dom = domain(site)
    clean = []
    for e in emails:
        e = e.strip(".").lower()
        if e.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")) or "example" in e or "sentry" in e:
            continue
        if e not in clean:
            clean.append(e)

    def rank(e: str) -> tuple[int, int]:
        local, dom = e.split("@", 1)
        same = 0 if site_dom and (dom == site_dom or dom.endswith("." + site_dom)) else 1
        return same, 0 if local in GENERIC_LOCAL else 1
    clean.sort(key=rank)
    return clean[0] if clean else ""


# ------------------------------------------------------------------ analisi del sito

def site_signals(html: str, url: str, final_url: str, ms: int, now_year: int) -> dict:
    """Cosa dice la home di un'attività (senza modelli: solo testo e link)."""
    low = html.lower()
    years = [int(y) for y in RX_YEAR.findall(html)]
    year = max(years) if years else None
    mailtos = re.findall(r"mailto:([^\"'?>\s]+)", html, re.IGNORECASE)
    emails = mailtos + RX_EMAIL.findall(re.sub(r"<[^>]+>", " ", html))
    m = CONTACT_LINK.search(html)
    return {
        "reachable": True,
        "https": final_url.startswith("https://"),
        "mobile": 'name="viewport"' in low or "name='viewport'" in low,
        "booking": bool(BOOKING.search(html)),
        "shop": bool(SHOP.search(html)),
        "year": year,
        "outdated": bool(year and year <= now_year - 4),
        "ms": ms,
        "email": pick_email(emails, final_url or url),
        "contact_url": urljoin(final_url or url, m.group(1)) if m else "",
    }


async def analyze_site(http: httpx.AsyncClient, url: str, now_year: int | None = None) -> dict:
    if not url:
        return {"reachable": False, "none": True}
    from .mail_habits import public_https
    target = url if url.startswith("http") else "https://" + url
    if not public_https(target.replace("http://", "https://", 1)):
        return {"reachable": False}
    t0 = time.monotonic()
    try:
        r = await http.get(target, follow_redirects=True, timeout=10,
                           headers={"User-Agent": "Mozilla/5.0 (compatible; AlfredLeads/1.0)"})
        html = r.text[:600_000] if r.status_code < 400 else ""
    except (httpx.HTTPError, ValueError):
        return {"reachable": False}
    if not html:
        return {"reachable": False}
    return site_signals(html, target, str(r.url), int((time.monotonic() - t0) * 1000),
                        now_year or _local(int(time.time() * 1000)).year)


def score(place: dict, sig: dict, offer: str) -> tuple[int, list[str]]:
    w = WEIGHTS.get(offer, WEIGHTS["altro"])
    hits: dict[str, dict] = {}
    if sig.get("none"):
        hits["no_site"] = {}
    elif not sig.get("reachable"):
        hits["unreachable"] = {}
    else:
        if sig.get("outdated"):
            hits["outdated"] = {"year": sig.get("year")}
        if not sig.get("https"):
            hits["no_https"] = {}
        if not sig.get("mobile"):
            hits["no_mobile"] = {}
        if (sig.get("ms") or 0) > 3000:
            hits["slow"] = {"ms": sig["ms"]}
        if not sig.get("booking"):
            hits["no_booking"] = {}
        if not sig.get("shop"):
            hits["no_shop"] = {}
    if sig.get("none") or not sig.get("reachable"):     # senza sito non prenota e non vende online
        hits.setdefault("no_booking", {})
        hits.setdefault("no_shop", {})
    if (place.get("reviews") or 0) >= 150:
        hits["busy"] = {"reviews": place["reviews"]}
    if place.get("rating") and place["rating"] < 3.8 and (place.get("reviews") or 0) >= 20:
        hits["low_rating"] = {"rating": place["rating"]}
    total, reasons = 0, []
    for k, v in sorted(hits.items(), key=lambda kv: -w.get(kv[0], 0)):
        if w.get(k):
            total += w[k]
            reasons.append(REASON[k].format(**v))
    return min(100, total), reasons


# ------------------------------------------------------------------ Google Places

class PlacesSearch:
    def __init__(self, http: httpx.AsyncClient, key: str | None = None):
        self.http = http
        self.key = key if key is not None else os.getenv("GOOGLE_PLACES_API_KEY", "")

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    async def search(self, text: str, limit: int = MAX_RESULTS) -> list[dict]:
        r = await self.http.post(SEARCH_URL, json={"textQuery": text, "languageCode": "it", "regionCode": "IT",
                                                   "maxResultCount": max(1, min(limit, MAX_RESULTS))},
                                 headers={"X-Goog-Api-Key": self.key, "X-Goog-FieldMask": FIELDS}, timeout=20)
        r.raise_for_status()
        out = []
        for p in r.json().get("places", []):
            if p.get("businessStatus") not in (None, "OPERATIONAL"):
                continue
            out.append({"place_id": p.get("id", ""), "name": (p.get("displayName") or {}).get("text", ""),
                        "address": p.get("formattedAddress", ""), "phone": p.get("nationalPhoneNumber", ""),
                        "website": p.get("websiteUri", ""), "rating": p.get("rating"),
                        "reviews": p.get("userRatingCount"),
                        "category": (p.get("primaryTypeDisplayName") or {}).get("text", "")})
        return out


# ------------------------------------------------------------------ archivio

COLS = ("id", "user_id", "place_id", "name", "category", "address", "phone", "website", "email", "contact_url",
        "rating", "reviews", "offer", "score", "reasons", "status", "notes", "query", "next_at", "contacted_at",
        "channel", "replied_at", "followup_proposed", "created", "updated")


class LeadStore:
    def __init__(self, db, clock: Callable[[], float] = time.time):
        self.db, self.clock = db, clock

    def _now(self) -> int:
        return int(self.clock() * 1000)

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.cleanup()

    async def cleanup(self) -> int:
        """Lead mai contattati (nuovi, scartati) più vecchi di 30 giorni: via, con la loro cronologia."""
        cut = self._now() - KEEP_UNTOUCHED_DAYS * 86400_000
        cur = await self.db.execute("SELECT id FROM leads WHERE status IN ('nuovo','scartato') AND contacted_at IS NULL "
                                    "AND updated < ?", (cut,))
        ids = [r[0] for r in await cur.fetchall()]
        for i in ids:
            await self.db.execute("DELETE FROM lead_log WHERE lead_id=?", (i,))
            await self.db.execute("DELETE FROM leads WHERE id=?", (i,))
        await self.db.commit()
        return len(ids)

    def _row(self, r) -> dict:
        d = dict(zip(COLS, r))
        d["reasons"] = json.loads(d["reasons"] or "[]")
        return d

    async def get(self, uid: str, lid: int) -> dict | None:
        cur = await self.db.execute(f"SELECT {','.join(COLS)} FROM leads WHERE id=? AND user_id=?", (lid, uid))
        r = await cur.fetchone()
        return self._row(r) if r else None

    async def list(self, uid: str, status: str | None = None, limit: int = 200) -> list[dict]:
        q = f"SELECT {','.join(COLS)} FROM leads WHERE user_id=?"
        args: list = [uid]
        if status:
            q += " AND status=?"
            args.append(status)
        q += " ORDER BY CASE status WHEN 'risposto' THEN 0 WHEN 'da_contattare' THEN 1 WHEN 'contattato' THEN 2 " \
             "WHEN 'nuovo' THEN 3 WHEN 'cliente' THEN 4 ELSE 5 END, score DESC, id DESC LIMIT ?"
        args.append(limit)
        cur = await self.db.execute(q, args)
        return [self._row(r) for r in await cur.fetchall()]

    async def blocked(self, uid: str, *keys: str) -> bool:
        keys = tuple(k.lower() for k in keys if k)
        if not keys:
            return False
        cur = await self.db.execute(f"SELECT 1 FROM lead_blocklist WHERE user_id=? AND key IN ({','.join('?' * len(keys))})",
                                    (uid, *keys))
        return await cur.fetchone() is not None

    @staticmethod
    def keys_of(lead: dict) -> list[str]:
        keys = [lead.get("place_id") or ""]
        d = domain(lead.get("website", ""))
        if d:
            keys.append("dom:" + d)
        if lead.get("email"):
            keys.append("mail:" + lead["email"].lower())
            if domain(lead["email"]) not in FREE_MAIL:
                keys.append("dom:" + domain(lead["email"]))
        return [k for k in keys if k]

    async def add(self, uid: str, place: dict, sig: dict, offer: str, query: str) -> int | None:
        """Nuovo lead; None se è nella lista nera o già presente (stesso id Google o stesso sito)."""
        lead = {**place, "email": sig.get("email", "")}
        keys = self.keys_of(lead)
        if await self.blocked(uid, *keys):
            return None
        dom = domain(place.get("website", ""))
        cur = await self.db.execute(
            "SELECT id FROM leads WHERE user_id=? AND (place_id=? OR (?<>'' AND website<>'' AND "
            "replace(replace(replace(lower(website),'https://',''),'http://',''),'www.','') LIKE ? || '%'))",
            (uid, place.get("place_id") or "-", dom, dom))
        if await cur.fetchone():
            return None
        sc, reasons = score(place, sig, offer)
        now = self._now()
        cur = await self.db.execute(
            "INSERT INTO leads(user_id, place_id, name, category, address, phone, website, email, contact_url, rating, "
            "reviews, offer, score, reasons, query, created, updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (uid, place.get("place_id", ""), place.get("name", "")[:120], place.get("category", "")[:60],
             place.get("address", "")[:200], place.get("phone", "")[:40], place.get("website", "")[:300],
             sig.get("email", "")[:120], sig.get("contact_url", "")[:300], place.get("rating"), place.get("reviews"),
             offer, sc, json.dumps(reasons, ensure_ascii=False), query[:120], now, now))
        await self.db.commit()
        return int(cur.lastrowid)

    async def log(self, lid: int, kind: str, text: str = "") -> None:
        await self.db.execute("INSERT INTO lead_log(lead_id, ts, kind, text) VALUES (?,?,?,?)",
                              (lid, self._now(), kind, text[:500]))

    async def history(self, lid: int, limit: int = 10) -> list[dict]:
        cur = await self.db.execute("SELECT ts, kind, text FROM lead_log WHERE lead_id=? ORDER BY id DESC LIMIT ?",
                                    (lid, limit))
        return [{"ts": a, "kind": b, "text": c} for a, b, c in await cur.fetchall()]

    async def update(self, uid: str, lid: int, status: str | None = None, note: str | None = None,
                     next_at: int | None = None, channel: str | None = None, email: str | None = None) -> dict | None:
        lead = await self.get(uid, lid)
        if lead is None:
            return None
        now = self._now()
        sets, args = ["updated=?"], [now]
        if status and status in STATUSES and status != lead["status"]:
            sets.append("status=?")
            args.append(status)
            if status == "contattato":
                sets += ["contacted_at=?", "followup_proposed=0"]
                args.append(now)
                if channel:
                    sets.append("channel=?")
                    args.append(channel)
            await self.log(lid, "stato", f"{STATUS_LABEL[lead['status']]} → {STATUS_LABEL[status]}"
                           + (f" ({channel})" if channel else ""))
        if note:
            stamp = _local(now).strftime("%d/%m")
            sets.append("notes=?")
            args.append(((lead["notes"] + "\n") if lead["notes"] else "") + f"{stamp}: {note.strip()[:400]}")
            await self.log(lid, "nota", note)
        if next_at is not None:
            sets.append("next_at=?")
            args.append(next_at or None)
        if email is not None and RX_EMAIL.fullmatch(email.strip()):
            sets.append("email=?")
            args.append(email.strip().lower())
        await self.db.execute(f"UPDATE leads SET {', '.join(sets)} WHERE id=? AND user_id=?", (*args, lid, uid))
        await self.db.commit()
        return await self.get(uid, lid)

    async def block(self, uid: str, lid: int, reason: str = "") -> dict | None:
        lead = await self.get(uid, lid)
        if lead is None:
            return None
        now = self._now()
        for k in self.keys_of(lead):
            await self.db.execute("INSERT OR IGNORE INTO lead_blocklist(user_id, key, reason, created) VALUES (?,?,?,?)",
                                  (uid, k.lower(), reason[:200], now))
        await self.log(lid, "non_contattare", reason)
        await self.db.execute("UPDATE leads SET status='scartato', next_at=NULL, updated=? WHERE id=?", (now, lid))
        await self.db.commit()
        return lead

    async def delete(self, uid: str, lid: int) -> bool:
        cur = await self.db.execute("DELETE FROM leads WHERE id=? AND user_id=?", (lid, uid))
        if cur.rowcount:
            await self.db.execute("DELETE FROM lead_log WHERE lead_id=?", (lid,))
        await self.db.commit()
        return cur.rowcount > 0

    async def by_sender(self, uid: str, sender: str) -> list[dict]:
        """Lead contattati che corrispondono a chi ha scritto (stessa email, o stesso dominio se non è gratuito)."""
        sender = (sender or "").lower()
        dom = domain(sender)
        out = []
        for lead in await self.list(uid, "contattato"):
            if lead["email"] and lead["email"].lower() == sender or dom and dom not in FREE_MAIL and dom in (domain(lead["website"]), domain(lead["email"])):
                out.append(lead)
        return out

    async def mark_reply(self, uid: str, lid: int, subject: str) -> None:
        now = self._now()
        await self.db.execute("UPDATE leads SET status='risposto', replied_at=?, updated=? WHERE id=? AND user_id=?",
                              (now, now, lid, uid))
        await self.log(lid, "risposta", subject)
        await self.db.commit()

    async def due(self) -> tuple[list[dict], list[dict]]:
        """(richiami da proporre: contattati da 7 giorni senza risposta; promemoria con data arrivata)."""
        now = self._now()
        cur = await self.db.execute(
            f"SELECT {','.join(COLS)} FROM leads WHERE status='contattato' AND followup_proposed=0 AND "
            "contacted_at < ?", (now - FOLLOWUP_DAYS * 86400_000,))
        follow = [self._row(r) for r in await cur.fetchall()]
        cur = await self.db.execute(f"SELECT {','.join(COLS)} FROM leads WHERE next_at IS NOT NULL AND next_at <= ? "
                                    "AND status NOT IN ('scartato','cliente')", (now,))
        remind = [self._row(r) for r in await cur.fetchall()]
        return follow, remind

    async def set_flag(self, lid: int, followup: bool = False, clear_next: bool = False) -> None:
        if followup:
            await self.db.execute("UPDATE leads SET followup_proposed=1 WHERE id=?", (lid,))
        if clear_next:
            await self.db.execute("UPDATE leads SET next_at=NULL WHERE id=?", (lid,))
        await self.db.commit()


def app_item(lead: dict) -> dict:
    return {"id": lead["id"], "name": lead["name"], "category": lead["category"], "address": lead["address"],
            "phone": lead["phone"], "website": lead["website"], "email": lead["email"],
            "contactUrl": lead["contact_url"], "rating": lead["rating"], "reviews": lead["reviews"],
            "score": lead["score"], "reasons": lead["reasons"], "status": lead["status"], "notes": lead["notes"],
            "offer": lead["offer"], "nextAt": lead["next_at"], "contactedAt": lead["contacted_at"],
            "channel": lead["channel"]}


def line(lead: dict) -> str:
    bits = [f"n° {lead['id']} {lead['name']}", f"punteggio {lead['score']}", STATUS_LABEL[lead["status"]],
            f"☎ {lead['phone']}" if lead.get("phone") else "☎ non su Google"]
    if lead.get("website"):
        bits.append(domain(lead["website"]))
    if lead["category"]:
        bits.insert(1, lead["category"])
    out = " · ".join(bits)
    if lead["reasons"]:
        out += " — " + "; ".join(lead["reasons"][:3])
    return out


# ------------------------------------------------------------------ servizio: risposte e richiami

Notify = Callable[[str, str, str, dict | None], Awaitable[None]]


class Leads:
    def __init__(self, store: LeadStore, places: PlacesSearch | None, http: httpx.AsyncClient | None):
        self.store, self.places, self.http = store, places, http
        self.notify: Notify | None = None
        self.on_change: Callable[[str], Awaitable[None]] | None = None
        self._task: asyncio.Task | None = None

    async def changed(self, uid: str) -> None:
        if self.on_change is not None:
            await self.on_change(uid)

    async def on_email(self, uid: str, data: dict) -> list[int]:
        """Email nuova: se viene da un lead contattato → «ha risposto» e avviso."""
        hits = await self.store.by_sender(uid, data.get("from", ""))
        for lead in hits:
            await self.store.mark_reply(uid, lead["id"], data.get("subject", ""))
            if self.notify:
                await self.notify(uid, f"📬 {lead['name']} ti ha risposto",
                                  f"«{data.get('subject', '')}» — il lead n° {lead['id']} ora è «ha risposto».",
                                  {"id": f"lead-reply-{lead['id']}", "rule": "",
                                   "accept": f"Leggi la risposta di {lead['name']} (lead n° {lead['id']}) e aiutami "
                                             "a rispondere", "acceptLabel": "Leggi e rispondi"})
        if hits:
            await self.changed(uid)
        return [x["id"] for x in hits]

    async def tick(self) -> None:
        follow, remind = await self.store.due()
        for lead in follow:
            await self.store.set_flag(lead["id"], followup=True)
            if self.notify:
                await self.notify(lead["user_id"], f"↩ Richiamo: {lead['name']}",
                                  f"L'hai contattato {FOLLOWUP_DAYS} giorni fa ({lead['channel'] or 'canale non indicato'})"
                                  " e non ha risposto. Un solo richiamo, gentile, è normale; poi si lascia stare.",
                                  {"id": f"lead-follow-{lead['id']}", "rule": "",
                                   "accept": f"Prepara il richiamo per il lead n° {lead['id']}",
                                   "acceptLabel": "Prepara il richiamo"})
        for lead in remind:
            await self.store.set_flag(lead["id"], clear_next=True)
            if self.notify:
                await self.notify(lead["user_id"], f"⏰ Lead: {lead['name']}",
                                  f"Avevi segnato di risentire {lead['name']} oggi."
                                  + (f" Note: {lead['notes'].splitlines()[-1]}" if lead["notes"] else ""),
                                  {"id": f"lead-remind-{lead['id']}", "rule": "",
                                   "accept": f"Aiutami a ricontattare il lead n° {lead['id']}",
                                   "acceptLabel": "Ricontatta"})
        await self.store.cleanup()

    def start(self, interval_s: float = 3600) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(interval_s))

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self, interval_s: float) -> None:
        while True:
            await asyncio.sleep(interval_s)
            try:
                await self.tick()
            except Exception:
                log.exception("Lead: giro non riuscito")


# ------------------------------------------------------------------ tool (esperto Business)

_leads: Leads | None = None


def configure(leads: Leads | None) -> None:
    global _leads
    _leads = leads


def _uid() -> str:
    from .tools import _turn
    return _turn().user_id


class _FindIn(BaseModel):
    cosa: str = Field(description="tipo di attività da cercare, es. 'ristoranti', 'dentisti', 'palestre', "
                                  "'parrucchieri', 'b&b'")
    dove: str = Field(description="città o zona, es. 'Roma Nord', 'Monteverde Roma', 'Frosinone'")
    offerta: Literal["sito", "prenotazioni", "ecommerce", "automazione", "app", "altro"] = Field(
        description="cosa vende l'utente: decide quali segnali contano nel punteggio")
    quanti: int = Field(default=10, description="quanti risultati (massimo 20)")


@tool(args_schema=_FindIn)
async def trova_lead(cosa: str, dove: str, offerta: str, quanti: int = 10) -> str:
    """Trova clienti potenziali: attività reali su Google (nome, telefono, sito, recensioni), guarda il loro sito e
    dà un punteggio su quanto hanno bisogno di quello che l'utente vende, con i motivi. Li salva nella sezione
    Clienti (niente doppioni, niente chi è nella lista «non contattare»)."""
    if _leads is None or _leads.places is None or not _leads.places.enabled:
        return "Ricerca clienti non disponibile: serve GOOGLE_PLACES_API_KEY sul server."
    uid = _uid()
    try:
        found = await _leads.places.search(f"{cosa} {dove}", quanti)
    except httpx.HTTPStatusError as e:
        if e.response.status_code in (401, 403):
            return "Google ha rifiutato la ricerca: controlla che «Places API (New)» sia abilitata sulla chiave."
        return f"Ricerca non riuscita (errore {e.response.status_code})."
    except httpx.HTTPError:
        return "Google Places non risponde: riprova tra poco."
    if not found:
        return f"Nessuna attività trovata per «{cosa}» a {dove}."
    sem = asyncio.Semaphore(5)

    async def one(p):
        async with sem:
            return p, await analyze_site(_leads.http, p["website"]) if _leads.http else {"reachable": False}
    added, skipped = [], 0
    for p, sig in await asyncio.gather(*(one(p) for p in found)):
        lid = await _leads.store.add(uid, p, sig, offerta, f"{cosa} {dove}")
        if lid is None:
            skipped += 1
        else:
            added.append(await _leads.store.get(uid, lid))
    await _leads.changed(uid)
    added.sort(key=lambda x: -x["score"])
    out = [f"Trovate {len(found)} attività per «{cosa}» a {dove}: {len(added)} nuove nella sezione Clienti"
           + (f", {skipped} già presenti o da non contattare" if skipped else "") + "."]
    out += [line(x) for x in added[:10]]
    out.append("Proponi all'utente i 3 con il punteggio più alto, SEMPRE con nome e numero di telefono (☎), e chiedi "
               "quale canale preferisce (telefono, "
               "LinkedIn, modulo contatti, di persona). Ricorda: email solo a chi ha chiesto informazioni o è cliente.")
    return "\n".join(out)


class _ListIn(BaseModel):
    stato: Literal["nuovo", "da_contattare", "contattato", "risposto", "cliente", "scartato"] | None = None


@tool(args_schema=_ListIn)
async def lead_elenco(stato: str | None = None) -> str:
    """I clienti potenziali salvati, dal più urgente (hanno risposto, da contattare) al meno."""
    if _leads is None:
        return "Sezione Clienti non disponibile."
    ls = await _leads.store.list(_uid(), stato, limit=30)
    return "\n".join(line(x) for x in ls) if ls else "Nessun lead" + (f" «{STATUS_LABEL[stato]}»." if stato else ".")


class _OneIn(BaseModel):
    numero: int = Field(description="numero del lead")


@tool(args_schema=_OneIn)
async def lead_scheda(numero: int) -> str:
    """Tutto su un lead, per preparare un messaggio o una telefonata: contatti, motivi del punteggio, note,
    cronologia. Scrivi poi tu il testo, personalizzato su questi fatti."""
    if _leads is None:
        return "Sezione Clienti non disponibile."
    lead = await _leads.store.get(_uid(), numero)
    if lead is None:
        return f"Nessun lead n° {numero}."
    hist = await _leads.store.history(numero, 6)
    rows = [line(lead), f"Indirizzo: {lead['address']}", f"Telefono: {lead['phone'] or '—'}",
            f"Sito: {lead['website'] or '—'}", f"Email trovata sul sito: {lead['email'] or '—'}",
            f"Pagina contatti: {lead['contact_url'] or '—'}",
            f"Recensioni: {lead['reviews'] or 0}, valutazione {lead['rating'] or '—'}",
            f"Offerta dell'utente: {OFFERS.get(lead['offer'], lead['offer'])}"]
    if lead["notes"]:
        rows.append("Note:\n" + lead["notes"])
    if hist:
        rows.append("Cronologia: " + "; ".join(f"{_local(h['ts']):%d/%m} {h['kind']} {h['text']}"
                                               for h in hist))
    rows.append("Messaggio: breve, su un problema concreto loro (i motivi sopra), una proposta piccola (una "
                "chiamata di 15 minuti, una prova), il nome dell'utente, e una frase per dire «non mi interessa». "
                "Niente promesse esagerate. Se è un contatto a freddo: telefonata, LinkedIn o modulo contatti, non email.")
    return "\n".join(rows)


class _UpdIn(BaseModel):
    numero: int
    stato: Literal["nuovo", "da_contattare", "contattato", "risposto", "cliente", "scartato"] | None = None
    canale: Literal["email", "telefono", "linkedin", "modulo", "di_persona", "altro"] | None = Field(
        default=None, description="come è stato contattato (con stato «contattato»)")
    nota: str | None = Field(default=None, description="es. «ha detto di richiamare a gennaio», «vuole un preventivo»")
    richiama_tra_giorni: int | None = Field(default=None, description="promemoria tra N giorni (0 = togli)")
    email: str | None = Field(default=None, description="email del lead se l'utente la conosce")


@tool(args_schema=_UpdIn)
async def lead_aggiorna(numero: int, stato: str | None = None, canale: str | None = None, nota: str | None = None,
                        richiama_tra_giorni: int | None = None, email: str | None = None) -> str:
    """Aggiorna un lead: stato («l'ho chiamato», «è diventato cliente», «scartalo»), nota, promemoria, email."""
    if _leads is None:
        return "Sezione Clienti non disponibile."
    uid = _uid()
    nxt = None
    if richiama_tra_giorni is not None:
        nxt = 0 if richiama_tra_giorni <= 0 else _leads.store._now() + int(richiama_tra_giorni) * 86400_000
    lead = await _leads.store.update(uid, numero, stato, nota, nxt, canale, email)
    if lead is None:
        return f"Nessun lead n° {numero}."
    await _leads.changed(uid)
    return "Aggiornato: " + line(lead) + (f" · promemoria tra {richiama_tra_giorni} giorni" if nxt else "")


class _MailIn(BaseModel):
    numero: int
    oggetto: str
    testo: str = Field(description="testo completo, in prima persona come l'utente, con firma")
    motivo: Literal["ha_chiesto_informazioni", "cliente", "risposta", "a_freddo"] = Field(
        description="perché si può scrivere a questo lead: ha chiesto informazioni, è già cliente, si risponde a un "
                    "suo messaggio; 'a_freddo' = mai sentito")


@tool(args_schema=_MailIn)
async def lead_proponi_email(numero: int, oggetto: str, testo: str, motivo: str) -> str:
    """Email a un lead, con la card di conferma (una per volta). Solo se c'è una base lecita: a freddo NON si
    manda (in Italia le email promozionali senza consenso sono vietate, anche a indirizzi pubblici)."""
    from . import assistant_tools as at
    if _leads is None:
        return "Sezione Clienti non disponibile."
    uid = _uid()
    lead = await _leads.store.get(uid, numero)
    if lead is None:
        return f"Nessun lead n° {numero}."
    if await _leads.store.blocked(uid, *LeadStore.keys_of(lead)):
        return f"{lead['name']} è nella lista «non contattare»: non gli scrivo."
    if motivo not in LAWFUL:
        return (f"A freddo non mando email a {lead['name']}: in Italia le email promozionali senza consenso sono "
                "vietate (art. 130 Codice privacy), anche se l'indirizzo è pubblico. Proponi invece una telefonata "
                f"({lead['phone'] or 'numero non trovato'}), un messaggio LinkedIn o il modulo contatti "
                f"({lead['contact_url'] or lead['website'] or 'non trovato'}): il testo puoi prepararlo tu.")
    if not lead["email"]:
        return f"Non ho un'email per {lead['name']}: chiedila all'utente e salvala con lead_aggiorna."
    if (err := await at._ready("gmail")):
        return err
    if "non le interessa" not in testo.lower() and "non ti interessa" not in testo.lower():
        testo = testo.rstrip() + "\n\nSe non le interessa, me lo scriva pure e non la ricontatterò."
    try:
        draft = await at._google.gmail.create_draft(uid, lead["email"], oggetto, testo)
    except at.GoogleNotConnected as e:
        return f"{e}. {at.NOT_CONNECTED}"
    draft_id, store, leads = draft.get("id"), _leads.store, _leads

    async def execute():
        await at._google.gmail.send_draft(uid, draft_id)
        await store.update(uid, numero, "contattato", f"email: {oggetto}", None, "email")
        await leads.changed(uid)
        return {"status": "done", "message": f"Email inviata a {lead['name']} ({lead['email']})"}

    async def on_cancel():
        return None

    preview = testo if len(testo) <= 600 else testo[:600] + "…"
    return await at._propose("lead.email", f"Email a {lead['name']}", f"{oggetto} → {lead['email']}", execute,
                             [f"A: {lead['email']} ({lead['name']})", f"Perché si può: {LAWFUL[motivo]}",
                              f"Oggetto: {oggetto}", preview, "Se annulli, la bozza resta in Gmail."],
                             on_cancel=on_cancel, agent="Business", facts={"recipients": [lead["email"]]})


class _BlockIn(BaseModel):
    numero: int
    motivo: str = Field(default="", description="es. «ha detto che non gli interessa»")


@tool(args_schema=_BlockIn)
async def lead_non_contattare(numero: int, motivo: str = "") -> str:
    """«Non mi interessa», «non contattarlo più»: il lead va nella lista nera (sito, email, id Google) e non verrà
    più proposto né contattato, neanche se ricompare in una ricerca."""
    if _leads is None:
        return "Sezione Clienti non disponibile."
    uid = _uid()
    lead = await _leads.store.block(uid, numero, motivo)
    if lead is None:
        return f"Nessun lead n° {numero}."
    await _leads.changed(uid)
    return f"{lead['name']} non verrà più contattato."


LEAD_TOOLS = [trova_lead, lead_elenco, lead_scheda, lead_aggiorna, lead_proponi_email, lead_non_contattare]
