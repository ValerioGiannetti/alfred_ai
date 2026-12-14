"""Rubrica del telefono (Android, permesso Contatti) — solo con «Rubrica per Alfred» acceso nell'app.

Regola: la rubrica INTERA non lascia mai il telefono e non va mai ai modelli.
- **Ricerca su richiesta.** Quando serve un contatto («scrivi a Marco», «chiama la mamma») il tool `cerca_contatto`
  chiede al telefono dell'utente (`contacts.lookup`). Il telefono cerca nella sua rubrica e risponde
  (`contacts.result`) con al massimo 5 contatti: nome, numeri, email. Solo quelli arrivano al modello del turno.
  Nulla viene salvato sul server.
- **Compleanni.** Il telefono manda solo nome e data dei compleanni salvati in rubrica (`contacts.sync`). Servono al
  briefing e al Consigliere («Oggi compie gli anni Luca: preparo gli auguri?»). Spegnendo la rubrica si cancellano.
- **Chiamate e messaggi.** `proponi_chiamata` e `proponi_messaggio` mostrano la card di conferma. Dopo il sì l'app
  apre il telefono o WhatsApp/SMS con il testo già scritto: l'ultimo tocco («chiama», «invia») resta all'utente.
  Non sono autorizzabili in modo permanente (autonomy.py).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from datetime import date, timedelta
from typing import Literal
from urllib.parse import quote

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from . import protocol as P

log = logging.getLogger(__name__)

MAX_RESULTS = 5
SCHEMA = """
CREATE TABLE IF NOT EXISTS contact_birthdays (
  user_id TEXT NOT NULL, name TEXT NOT NULL, month INTEGER NOT NULL, day INTEGER NOT NULL, year INTEGER,
  updated INTEGER NOT NULL, PRIMARY KEY (user_id, name, month, day));
"""
PHONE_RE = re.compile(r"^\+?[0-9][0-9 ()./-]{4,22}$")


class ContactsUnavailable(Exception):
    """Messaggio da riferire all'utente (telefono non collegato, rubrica spenta, nessuna risposta)."""


def _clean(s, n: int = 80) -> str:
    return re.sub(r"[\x00-\x1f<>]", " ", str(s or "")).strip()[:n]


class Contacts:
    def __init__(self, db, hub=None, timeout_s: float = 8.0):
        self.db = db
        self.hub = hub
        self.timeout_s = timeout_s
        self._waiting: dict[str, tuple[str, asyncio.Future]] = {}

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    # ---------------------------------------------------------------- ricerca sul telefono
    def _phones(self, uid: str) -> list:
        """Connessioni dell'app Android dell'utente (l'app desktop si presenta con deviceId «desktop-…»)."""
        if self.hub is None:
            return []
        return [c for c in self.hub.conns.get(uid, ()) if c.open and not str(c.device).startswith("desktop")]

    async def lookup(self, uid: str, query: str) -> list[dict]:
        query = _clean(query, 60)
        if not query:
            raise ContactsUnavailable("Serve un nome da cercare.")
        phones = self._phones(uid)
        if not phones:
            raise ContactsUnavailable("Il telefono non è collegato ad Alfred: la rubrica si legge solo da lì. "
                                      "Chiedi all'utente di aprire l'app sul telefono, oppure il numero o l'indirizzo.")
        req = uuid.uuid4().hex
        fut = asyncio.get_running_loop().create_future()
        self._waiting[req] = (uid, fut)
        try:
            sent = False
            for c in phones:
                sent |= await c.send(P.envelope(P.CONTACTS_LOOKUP, {"reqId": req, "query": query}))
            if not sent:
                raise ContactsUnavailable("Il telefono non risponde: chiedi all'utente il numero o l'indirizzo.")
            try:
                payload = await asyncio.wait_for(fut, self.timeout_s)
            except asyncio.TimeoutError:
                raise ContactsUnavailable("Il telefono non ha risposto in tempo: chiedi all'utente il numero o "
                                          "l'indirizzo.") from None
        finally:
            self._waiting.pop(req, None)
        err = payload.get("error")
        if err == "off":
            raise ContactsUnavailable("La rubrica non è condivisa con Alfred: si accende nell'app in Impostazioni → "
                                      "Rubrica. Intanto chiedi all'utente il numero o l'indirizzo.")
        if err:
            raise ContactsUnavailable("Rubrica non leggibile sul telefono: chiedi all'utente il numero o l'indirizzo.")
        out = []
        for m in (payload.get("matches") or [])[:MAX_RESULTS]:
            if not isinstance(m, dict) or not _clean(m.get("name")):
                continue
            out.append({"name": _clean(m.get("name")),
                        "phones": [_clean(p, 30) for p in (m.get("phones") or [])[:4] if _clean(p, 30)],
                        "emails": [_clean(e, 100) for e in (m.get("emails") or [])[:4] if _clean(e, 100)]})
        return out

    def resolve(self, uid: str, payload: dict) -> bool:
        """Risposta del telefono: vale solo per una richiesta aperta dello STESSO utente."""
        req = str(payload.get("reqId") or "")
        item = self._waiting.get(req)
        if item is None or item[0] != uid or item[1].done():
            return False
        item[1].set_result(payload)
        return True

    # ---------------------------------------------------------------- compleanni
    async def save_birthdays(self, uid: str, items: list[dict]) -> int:
        rows, now = [], int(time.time() * 1000)
        for b in items[:2000]:
            name = _clean(b.get("name"))
            try:
                month, day = int(b.get("month")), int(b.get("day"))
                date(2000, month, day)            # 29 febbraio compreso
            except (TypeError, ValueError):
                continue
            year = b.get("year")
            year = int(year) if isinstance(year, int) and 1900 <= year <= date.today().year else None
            if name:
                rows.append((uid, name, month, day, year, now))
        await self.db.execute("DELETE FROM contact_birthdays WHERE user_id=?", (uid,))
        await self.db.executemany("INSERT OR REPLACE INTO contact_birthdays VALUES (?,?,?,?,?,?)", rows)
        await self.db.commit()
        return len(rows)

    async def clear(self, uid: str) -> None:
        await self.db.execute("DELETE FROM contact_birthdays WHERE user_id=?", (uid,))
        await self.db.commit()

    async def upcoming(self, uid: str, today: date, days: int = 1) -> list[dict]:
        """Compleanni da oggi a oggi+days (compresi), in ordine di data."""
        cur = await self.db.execute("SELECT name, month, day, year FROM contact_birthdays WHERE user_id=?", (uid,))
        rows = await cur.fetchall()
        out = []
        for i in range(days + 1):
            d = today + timedelta(days=i)
            for name, month, day, year in rows:
                # chi è nato il 29 febbraio, negli anni non bisestili, si festeggia il 28
                hit = (month, day) == (d.month, d.day) or (
                    (month, day) == (2, 29) and (d.month, d.day) == (2, 28) and not _leap(d.year))
                if hit:
                    out.append({"name": name, "date": d.isoformat(), "in_days": i,
                                "age": d.year - year if year else None})
        return out

    async def overview(self, uid: str, today: date) -> list[dict]:
        return await self.upcoming(uid, today, 1)


def _leap(y: int) -> bool:
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)


# =========================================================================== tool (agente Comunicazioni)
_contacts: Contacts | None = None


def configure(contacts: Contacts | None) -> None:
    global _contacts
    _contacts = contacts


def _digits_intl(number: str) -> str:
    """Numero per wa.me: solo cifre, con il prefisso internazionale (senza prefisso si assume l'Italia)."""
    n = re.sub(r"[^\d+]", "", number)
    if n.startswith("00"):
        n = "+" + n[2:]
    if not n.startswith("+"):
        n = "+39" + n
    return n[1:]


class LookupInput(BaseModel):
    nome: str = Field(description="Nome o parte del nome come l'utente l'ha detto (es. 'Marco', 'mamma', 'dottor Rossi')")


@tool(args_schema=LookupInput)
async def cerca_contatto(nome: str) -> str:
    """Cerca una persona nella rubrica del telefono dell'utente: restituisce nome, numeri ed email (max 5 contatti).
    Usala quando l'utente vuole scrivere, chiamare o mandare un messaggio a qualcuno senza dare il recapito."""
    from .tools import _turn
    if _contacts is None:
        return "Rubrica non disponibile: chiedi all'utente il numero o l'indirizzo."
    try:
        found = await _contacts.lookup(_turn().user_id, nome)
    except ContactsUnavailable as e:
        return str(e)
    if not found:
        return f"Nessun contatto «{nome}» in rubrica: chiedi all'utente il nome com'è salvato o il recapito."
    lines = [f"Contatti trovati per «{nome}» (dalla rubrica del telefono, dati dell'utente):"]
    for m in found:
        lines.append(f"- {m['name']}: tel {', '.join(m['phones']) or '—'}; email {', '.join(m['emails']) or '—'}")
    if len(found) > 1:
        lines.append("Più di un contatto: se non è chiaro quale, chiedi all'utente prima di proporre.")
    return "\n".join(lines)


class BirthdaysInput(BaseModel):
    giorni: int = Field(default=30, ge=0, le=366, description="Quanti giorni guardare avanti da oggi")


@tool(args_schema=BirthdaysInput)
async def compleanni_rubrica(giorni: int = 30) -> str:
    """Compleanni dei prossimi giorni salvati nella rubrica del telefono (se l'utente la condivide)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from .tools import _turn
    if _contacts is None:
        return "Rubrica non disponibile."
    t = _turn()
    today = datetime.now(ZoneInfo(t.tz)).date()
    found = await _contacts.upcoming(t.user_id, today, giorni)
    if not found:
        return (f"Nessun compleanno in rubrica nei prossimi {giorni} giorni (o la rubrica non è condivisa: "
                "Impostazioni → Rubrica nell'app).")
    return "\n".join(f"- {b['date']}: {b['name']}" + (f" ({b['age']} anni)" if b["age"] else "") for b in found)


class CallInput(BaseModel):
    numero: str = Field(description="Numero di telefono (da cerca_contatto o detto dall'utente)")
    nome: str = Field(description="Nome della persona")


@tool(args_schema=CallInput)
async def proponi_chiamata(numero: str, nome: str) -> str:
    """Propone di chiamare qualcuno: dopo la conferma l'app apre il telefono con il numero pronto (l'utente
    preme «chiama»). Solo se l'utente ha chiesto di chiamare."""
    from .assistant_tools import _propose
    if not PHONE_RE.match(numero.strip()):
        return "Numero non valido: cercalo con cerca_contatto o chiedilo all'utente."
    num, who = numero.strip(), _clean(nome)

    async def execute():
        return {"status": "done", "message": f"Apro la chiamata a {who}", "url": "tel:" + re.sub(r"[^\d+]", "", num)}

    return await _propose("phone.call", f"Chiama {who}", num, execute, [f"Numero: {num}",
                          "Si apre il telefono con il numero pronto: la chiamata parte quando premi «chiama»."],
                          agent="Comunicazioni")


class MessageInput(BaseModel):
    numero: str = Field(description="Numero di telefono (da cerca_contatto o detto dall'utente)")
    nome: str = Field(description="Nome della persona")
    testo: str = Field(description="Testo del messaggio, in prima persona come l'utente")
    app: Literal["whatsapp", "sms"] = Field(default="whatsapp", description="whatsapp (predefinito) o sms")


@tool(args_schema=MessageInput)
async def proponi_messaggio(numero: str, nome: str, testo: str, app: str = "whatsapp") -> str:
    """Prepara un messaggio WhatsApp o SMS: dopo la conferma l'app apre WhatsApp/SMS con il testo già scritto
    (l'utente preme «invia»). Solo se l'utente ha chiesto di scrivere a qualcuno."""
    from .assistant_tools import _propose
    if not PHONE_RE.match(numero.strip()):
        return "Numero non valido: cercalo con cerca_contatto o chiedilo all'utente."
    num, who, body = numero.strip(), _clean(nome), str(testo or "").strip()[:2000]
    if not body:
        return "Manca il testo del messaggio."
    if app == "sms":
        url = f"smsto:{re.sub(r'[^0-9+]', '', num)}?body={quote(body)}"
    else:
        url = f"https://wa.me/{_digits_intl(num)}?text={quote(body)}"
    label = "WhatsApp" if app != "sms" else "SMS"

    async def execute():
        return {"status": "done", "message": f"Apro {label} con il messaggio per {who}", "url": url}

    preview = body if len(body) <= 600 else body[:600] + "…"
    return await _propose("phone.message", f"{label} a {who}", f"{num}: {preview[:80]}", execute,
                          [f"A: {who} ({num})", preview,
                           f"Si apre {label} con il testo pronto: parte quando premi «invia»."],
                          agent="Comunicazioni")


CONTACT_TOOLS = [cerca_contatto, compleanni_rubrica, proponi_chiamata, proponi_messaggio]
