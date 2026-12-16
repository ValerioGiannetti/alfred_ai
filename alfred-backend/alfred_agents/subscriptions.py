"""Abbonamenti e bollette: quanto spendi ogni mese, cosa si rinnova e quando, avviso prima del rinnovo.

Fonti:
- **Email di ricevute e fatture**, SOLO con «Lettura delle ricevute» accesa (impostazione `subs_email`, spenta
  finché non la accendi). Si cercano in Gmail le email degli ultimi 13 mesi con parole come fattura, ricevuta,
  rinnovo, abbonamento, receipt, invoice, bolletta. Al modello veloce vanno **solo mittente, oggetto, data e
  anteprima** (~240 caratteri) di quelle email: niente testo completo, niente allegati.
- **App di finanza** (`FINANCE_API_URL`), se collegata: i suoi abbonamenti.

Il modello estrae da ogni email servizio, importo e tipo (abbonamento, bolletta, acquisto singolo). Il CODICE
raggruppa per servizio e riconosce le spese che si ripetono (intervallo mediano: ~7 giorni = settimanale,
~30 = mensile, ~60 = bimestrale, ~90 = trimestrale, ~365 = annuale), calcola il costo al mese e il prossimo
rinnovo.

Avvisi: 7 giorni prima di un rinnovo mensile o più breve, 30 giorni prima di uno annuale, una volta per rinnovo.
Con «da disdire» (`segna_abbonamento`) Pratiche prepara la disdetta: parte solo con la tua conferma.
"""
from __future__ import annotations

import asyncio
import logging
import re
import statistics
import time
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

QUERY = ("newer_than:400d -in:spam (fattura OR ricevuta OR rinnovo OR abbonamento OR addebito OR bolletta OR receipt "
         "OR invoice OR subscription OR \"payment received\" OR \"pagamento ricevuto\")")
MAX_MAILS = 200
BATCH = 25
CADENCES = [(7, 3, "settimanale"), (30, 7, "mensile"), (61, 10, "bimestrale"), (91, 15, "trimestrale"),
            (182, 25, "semestrale"), (365, 40, "annuale")]
SCHEMA = """
CREATE TABLE IF NOT EXISTS subscriptions (
  user_id TEXT NOT NULL, key TEXT NOT NULL, service TEXT NOT NULL, kind TEXT NOT NULL, amount REAL,
  cadence_days INTEGER, cadence TEXT, last_date TEXT, next_date TEXT, source TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'attivo', alerted_for TEXT, updated INTEGER NOT NULL,
  PRIMARY KEY (user_id, key));
"""


class Receipt(BaseModel):
    n: int = Field(description="Numero dell'email nell'elenco")
    service: str = Field(description="Nome del servizio o fornitore, breve e normalizzato (es. 'Netflix', 'Enel "
                                     "Energia', 'Spotify', 'Palestra FitLife'); '' se non è una spesa")
    amount: float | None = Field(default=None, description="Importo in euro se scritto (es. 13.99), altrimenti null")
    kind: Literal["abbonamento", "bolletta", "acquisto", "altro"] = Field(
        description="abbonamento = servizio che si rinnova; bolletta = luce/gas/acqua/telefono/internet; "
                    "acquisto = pagamento singolo; altro = non è una spesa (newsletter, promozione…)")


class ReceiptBatch(BaseModel):
    items: list[Receipt] = Field(default_factory=list)


EXTRACT_PROMPT = """Ecco alcune email (mittente, oggetto, data, anteprima). Per ognuna dimmi se è una spesa e quale:
servizio, importo (solo se scritto) e tipo. Le promozioni e le newsletter sono «altro». Non inventare importi.

{mails}"""


def _key(service: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", service.lower()).strip()[:60]


def cadence_of(dates: list[date]) -> tuple[int, str] | None:
    """Cadenza dalla mediana degli intervalli tra le date (almeno 2 pagamenti)."""
    ds = sorted(set(dates))
    if len(ds) < 2:
        return None
    gaps = [(b - a).days for a, b in zip(ds, ds[1:]) if (b - a).days > 2]
    if not gaps:
        return None
    med = statistics.median(gaps)
    for days, tol, name in CADENCES:
        if abs(med - days) <= tol:
            return days, name
    return None


PER_YEAR = {7: 52, 30: 12, 61: 6, 91: 4, 182: 2, 365: 1}


def monthly_cost(amount: float | None, cadence_days: int | None) -> float | None:
    """Costo al mese: un mensile da 13,99 € costa 13,99 € al mese, un annuale da 120 € 10 € al mese."""
    if amount is None or not cadence_days:
        return None
    return round(amount * PER_YEAR.get(cadence_days, 365 / cadence_days) / 12, 2)


def group_receipts(found: list[dict]) -> list[dict]:
    """[{service, kind, amount, date, sender}] → spese ricorrenti con cadenza, ultimo importo e prossimo rinnovo."""
    by: dict[str, list[dict]] = {}
    for f in found:
        if f["kind"] in ("abbonamento", "bolletta") and f["service"]:
            by.setdefault(_key(f["service"]), []).append(f)
    out = []
    for key, rows in by.items():
        rows.sort(key=lambda r: r["date"])
        cad = cadence_of([r["date"] for r in rows])
        if cad is None:
            continue                       # un solo pagamento o intervalli irregolari: non è ricorrente (ancora)
        last = rows[-1]
        amount = next((r["amount"] for r in reversed(rows) if r.get("amount")), None)
        out.append({"key": key, "service": last["service"], "kind": last["kind"], "amount": amount,
                    "cadence_days": cad[0], "cadence": cad[1], "last_date": last["date"].isoformat(),
                    "next_date": (last["date"] + timedelta(days=cad[0])).isoformat(), "source": "email"})
    return out


class Subscriptions:
    def __init__(self, db, store, google=None, finance=None, extractor=None, svc=None):
        """`extractor`: modello veloce con output strutturato ReceiptBatch (brain.structured)."""
        self.db, self.store, self.google, self.finance = db, store, google, finance
        self.extractor, self.svc = extractor, svc
        self._task: asyncio.Task | None = None
        self._locks: dict[str, asyncio.Lock] = {}

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    async def email_on(self, uid: str) -> bool:
        return bool((await self.store.settings(uid)).get("subs_email"))

    # ---------------------------------------------------------------- lettura
    async def _mails(self, uid: str) -> list[dict]:
        if self.google is None or not getattr(self.google, "enabled", False):
            return []
        return await self.google.gmail.search(uid, QUERY, max_results=MAX_MAILS)

    async def _extract(self, mails: list[dict]) -> list[dict]:
        from langchain_core.messages import HumanMessage
        out: list[dict] = []
        for k in range(0, len(mails), BATCH):
            part = mails[k:k + BATCH]
            text = "\n".join(f"{i}. Da: {m.get('from', '')} | Oggetto: {m.get('subject', '')} | Data: "
                             f"{m.get('date', '')} | {m.get('snippet', '')[:240]}" for i, m in enumerate(part))
            try:
                batch = await self.extractor.ainvoke([HumanMessage(content=EXTRACT_PROMPT.format(mails=text))])
            except Exception:  # noqa: BLE001 — un blocco fallito non ferma gli altri
                log.exception("Ricevute: blocco non letto")
                continue
            for r in batch.items:
                if not (0 <= r.n < len(part)) or r.kind in ("altro", "acquisto") or not r.service.strip():
                    continue
                try:
                    d = parsedate_to_datetime(part[r.n].get("date", "")).date()
                except (TypeError, ValueError):
                    continue
                out.append({"service": r.service.strip()[:60], "kind": r.kind, "date": d,
                            "amount": r.amount if r.amount and 0 < r.amount < 10_000 else None,
                            "sender": part[r.n].get("from", "")})
        return out

    async def _from_finance(self) -> list[dict]:
        if self.finance is None:
            return []
        try:
            items = await self.finance.subscriptions()
        except Exception:  # noqa: BLE001
            log.exception("Abbonamenti dall'app di finanza non letti")
            return []
        out = []
        for s in items:
            name = str(s.get("name") or s.get("merchant") or "").strip()
            if not name:
                continue
            per = str(s.get("period") or s.get("frequency") or "monthly").lower()
            days = 365 if per.startswith(("y", "ann")) else 7 if per.startswith(("w", "sett")) else 30
            out.append({"key": _key(name), "service": name, "kind": "abbonamento",
                        "amount": float(s["amount"]) if s.get("amount") is not None else None,
                        "cadence_days": days, "cadence": {365: "annuale", 7: "settimanale"}.get(days, "mensile"),
                        "last_date": s.get("last_date"), "next_date": s.get("next_date"), "source": "finanza"})
        return out

    async def scan(self, uid: str) -> dict:
        """Rilegge le fonti e aggiorna l'elenco (lo stato «da disdire»/«ignorato» resta)."""
        lock = self._locks.setdefault(uid, asyncio.Lock())
        async with lock:
            found = await self._from_finance()
            mails = 0
            if await self.email_on(uid) and self.extractor is not None:
                ms = await self._mails(uid)
                mails = len(ms)
                found += group_receipts(await self._extract(ms))
            now = int(time.time() * 1000)
            for f in found:
                await self.db.execute(
                    "INSERT INTO subscriptions(user_id,key,service,kind,amount,cadence_days,cadence,last_date,"
                    "next_date,source,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,key) DO UPDATE SET "
                    "service=excluded.service, kind=excluded.kind, amount=COALESCE(excluded.amount, amount), "
                    "cadence_days=excluded.cadence_days, cadence=excluded.cadence, last_date=excluded.last_date, "
                    "next_date=excluded.next_date, source=excluded.source, updated=excluded.updated",
                    (uid, f["key"], f["service"], f["kind"], f.get("amount"), f.get("cadence_days"), f.get("cadence"),
                     f.get("last_date"), f.get("next_date"), f["source"], now))
            await self.db.commit()
            await self.store.update_settings(uid, {"subs_scanned": now})
            log.info("Abbonamenti di %s: %d email lette, %d spese ricorrenti", uid, mails, len(found))
            return {"mails": mails, "found": len(found)}

    async def list(self, uid: str, include_ignored: bool = False) -> list[dict]:
        cur = await self.db.execute(
            "SELECT key, service, kind, amount, cadence_days, cadence, last_date, next_date, source, status "
            "FROM subscriptions WHERE user_id=? ORDER BY kind, service", (uid,))
        keys = ("key", "service", "kind", "amount", "cadence_days", "cadence", "last_date", "next_date", "source",
                "status")
        rows = [dict(zip(keys, r)) for r in await cur.fetchall()]
        today = date.today()
        for r in rows:   # il prossimo rinnovo avanza da solo se la data è passata
            if r["next_date"] and r["cadence_days"]:
                nd = date.fromisoformat(r["next_date"])
                while nd < today:
                    nd += timedelta(days=r["cadence_days"])
                r["next_date"] = nd.isoformat()
            r["monthly"] = monthly_cost(r["amount"], r["cadence_days"])
        return [r for r in rows if include_ignored or r["status"] != "ignorato"]

    async def set_status(self, uid: str, key: str, status: str) -> None:
        await self.db.execute("UPDATE subscriptions SET status=? WHERE user_id=? AND key=?", (status, uid, key))
        await self.db.commit()

    async def find(self, uid: str, name: str) -> list[dict]:
        k = _key(name)
        rows = await self.list(uid, include_ignored=True)
        return [r for r in rows if r["key"] == k] or [r for r in rows if k and k in r["key"]]

    # ---------------------------------------------------------------- avvisi e giro settimanale
    async def due_alerts(self, uid: str, today: date) -> list[dict]:
        out = []
        for r in await self.list(uid):
            if r["kind"] != "abbonamento" or not r["next_date"] or r["status"] == "ignorato":
                continue
            ahead = 30 if (r["cadence_days"] or 0) >= 180 else 7
            nd = date.fromisoformat(r["next_date"])
            if today <= nd <= today + timedelta(days=ahead):
                out.append(r)
        return out

    async def alert(self, uid: str, today: date) -> int:
        from . import protocol as P
        n = 0
        cur = await self.db.execute("SELECT key, alerted_for FROM subscriptions WHERE user_id=?", (uid,))
        alerted = dict(await cur.fetchall())
        for r in await self.due_alerts(uid, today):
            if alerted.get(r["key"]) == r["next_date"]:
                continue
            price = f" ({r['amount']:.2f} €)".replace(".", ",") if r["amount"] else ""
            nd = date.fromisoformat(r["next_date"])
            text = (f"Il {nd:%d/%m} si rinnova **{r['service']}**{price}, {r['cadence']}. "
                    + ("L'avevi segnato da disdire: vuoi che prepari la disdetta?" if r["status"] == "da_disdire"
                       else "Lo tieni?"))
            pushed = await self.svc.push(uid, "Rinnovo in arrivo", text.replace("**", ""))
            await self.svc.hub.broadcast(uid, P.envelope(P.CHAT_REPLY, {
                "text": text, "agent": "Alfred", "pushed": pushed, "notify": True,
                "suggestion": {"id": f"subs-{r['key']}-{r['next_date']}", "rule": "subscription",
                               "accept": f"Aiutami a disdire {r['service']}", "acceptLabel": "Disdici"}}))
            await self.db.execute("UPDATE subscriptions SET alerted_for=? WHERE user_id=? AND key=?",
                                  (r["next_date"], uid, r["key"]))
            await self.db.commit()
            n += 1
        return n

    def start(self) -> None:
        if self._task is None and self.svc is not None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _loop(self) -> None:
        await asyncio.sleep(300)
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Abbonamenti: giro non riuscito")
            await asyncio.sleep(3600)

    async def tick(self) -> None:
        """Ogni ora: rilettura settimanale (di notte) e avvisi dei rinnovi (di giorno, 9-20)."""
        from zoneinfo import ZoneInfo
        for uid, st in (await self.store.all_settings()).items():
            if not st.get("subs_email") and self.finance is None:
                continue
            tz = ZoneInfo(await self.store.timezone(uid, getattr(self.svc.s, "timezone", "Europe/Rome")))
            now = datetime.now(tz)
            last = int(st.get("subs_scanned") or 0)
            if 2 <= now.hour < 6 and time.time() * 1000 - last > 6.5 * 86400 * 1000:
                await self.scan(uid)
            if 9 <= now.hour < 20:
                await self.alert(uid, now.date())


# =========================================================================== tool
_subs: Subscriptions | None = None


def configure(s: Subscriptions | None) -> None:
    global _subs
    _subs = s


def _eur(v: float | None) -> str:
    return "—" if v is None else f"{v:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


@tool
async def abbonamenti() -> str:
    """Abbonamenti e bollette dell'utente: quanto costano al mese, la cadenza e il prossimo rinnovo, con il totale
    mensile. Per «quanto spendo in abbonamenti?», «cosa si rinnova questo mese?», «che bollette ho?»."""
    from .tools import _turn
    if _subs is None:
        return "Gli abbonamenti non sono attivi su questo server."
    uid = _turn().user_id
    rows = await _subs.list(uid)
    if not rows:
        on = await _subs.email_on(uid)
        return ("Non ho ancora trovato abbonamenti o bollette. " + (
            "Le ricevute email sono attive: prova aggiorna_abbonamenti." if on else
            "La lettura delle ricevute nelle email è SPENTA: si accende con lettura_ricevute (solo mittente, oggetto "
            "e anteprima delle email di fatture e ricevute vanno al modello). Chiedi all'utente se vuole."))
    subs = [r for r in rows if r["kind"] == "abbonamento"]
    bills = [r for r in rows if r["kind"] == "bolletta"]
    total = sum(r["monthly"] or 0 for r in subs)
    lines = [f"Abbonamenti: {len(subs)}, circa {_eur(total)} al mese" + (" (alcuni senza importo)"
                                                                       if any(r["monthly"] is None for r in subs)
                                                                       else "")]
    for r in subs:
        flag = " — DA DISDIRE" if r["status"] == "da_disdire" else ""
        lines.append(f"- {r['service']}: {_eur(r['amount'])} {r['cadence']} (≈ {_eur(r['monthly'])}/mese), "
                     f"prossimo rinnovo {r['next_date']}{flag} [fonte: {r['source']}]")
    if bills:
        lines.append(f"Bollette: {len(bills)}")
        for r in bills:
            lines.append(f"- {r['service']}: ultima {_eur(r['amount'])}, {r['cadence']}, prossima attesa "
                         f"verso il {r['next_date']}")
    return "\n".join(lines)


@tool
async def aggiorna_abbonamenti() -> str:
    """Rilegge subito ricevute email (se attive) e app di finanza per aggiornare abbonamenti e bollette."""
    from .tools import _turn
    if _subs is None:
        return "Gli abbonamenti non sono attivi su questo server."
    uid = _turn().user_id
    r = await _subs.scan(uid)
    return f"Aggiornato: lette {r['mails']} email di ricevute, {r['found']} spese ricorrenti trovate. Usa abbonamenti."


class ToggleInput(BaseModel):
    attiva: bool = Field(description="true = accendi la lettura delle ricevute nelle email, false = spegnila")


@tool(args_schema=ToggleInput)
async def lettura_ricevute(attiva: bool) -> str:
    """Accende o spegne la lettura delle email di ricevute e fatture per trovare abbonamenti e bollette. SOLO se
    l'utente lo chiede o acconsente esplicitamente. Al modello vanno solo mittente, oggetto, data e anteprima di quelle
    email (niente testo completo né allegati)."""
    from .tools import _turn
    if _subs is None:
        return "Gli abbonamenti non sono attivi su questo server."
    uid = _turn().user_id
    await _subs.store.update_settings(uid, {"subs_email": attiva})
    if not attiva:
        return "FATTO: lettura delle ricevute spenta. Gli abbonamenti già trovati restano finché non li ignori."
    r = await _subs.scan(uid)
    return (f"FATTO: lettura delle ricevute accesa. Ho letto {r['mails']} email di ricevute e fatture e trovato "
            f"{r['found']} spese ricorrenti: usa abbonamenti per mostrarle.")


class MarkInput(BaseModel):
    servizio: str = Field(description="Nome del servizio, es. 'Netflix'")
    stato: Literal["attivo", "da_disdire", "ignorato"] = Field(
        description="da_disdire = l'utente vuole disdirlo (avviso prima del rinnovo); ignorato = non è un "
                    "abbonamento o non interessa; attivo = lo tiene")


@tool(args_schema=MarkInput)
async def segna_abbonamento(servizio: str, stato: str) -> str:
    """Segna un abbonamento come da disdire, da ignorare o di nuovo attivo. Per disdirlo davvero: Pratiche
    prepara la disdetta (email o PEC) con propose_email, che parte solo con la conferma."""
    from .tools import _turn
    if _subs is None:
        return "Gli abbonamenti non sono attivi su questo server."
    uid = _turn().user_id
    found = await _subs.find(uid, servizio)
    if len(found) != 1:
        return f"Nessun abbonamento «{servizio}»." if not found else "Più abbonamenti corrispondono: chiedi quale."
    await _subs.set_status(uid, found[0]["key"], stato)
    return f"FATTO: {found[0]['service']} segnato come {stato.replace('_', ' ')}."


SUBS_TOOLS = [abbonamenti, aggiorna_abbonamenti, lettura_ricevute, segna_abbonamento]
