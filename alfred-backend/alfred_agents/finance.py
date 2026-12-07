"""Finanze: Alfred LEGGE i dati dalla tua app di finanza tramite un'API di sola lettura (contratto in
docs/finance_api.yaml). Nessuna scrittura, nessun pagamento: Alfred non può spostare un euro.

Configurazione (.env):
  FINANCE_API_URL=https://tua-app/alfred/v1     (in prova: http://localhost:8090/alfred/v1 col server finto)
  FINANCE_API_TOKEN=...                          token Bearer di sola lettura
  FINANCE_ALLOWED_USERS=famiglia1/valerio        chi può vedere le finanze (vuoto = tutti gli utenti)

Convenzione importi: numeri con segno, negativo = uscita, positivo = entrata. Valuta ISO (EUR).
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .tools import _turn

log = logging.getLogger(__name__)


class FinanceUnavailable(Exception):
    pass


class FinanceClient:
    def __init__(self, base_url: str | None = None, token: str | None = None, allowed: str | None = None,
                 http: httpx.AsyncClient | None = None):
        self.base_url = (base_url if base_url is not None else os.getenv("FINANCE_API_URL") or "").rstrip("/")
        self.token = token if token is not None else os.getenv("FINANCE_API_TOKEN") or ""
        spec = allowed if allowed is not None else os.getenv("FINANCE_ALLOWED_USERS", "")
        self.allowed = {s.strip().replace("/", "_") for s in spec.split(",") if s.strip()}
        self.http = http or httpx.AsyncClient(timeout=12)

    @property
    def enabled(self) -> bool:
        return bool(self.base_url)

    def can_see(self, user_id: str) -> bool:
        return not self.allowed or user_id in self.allowed

    async def _get(self, path: str, params: dict | None = None) -> dict:
        if not self.enabled:
            raise FinanceUnavailable("app di finanza non collegata (FINANCE_API_URL)")
        try:
            r = await self.http.get(f"{self.base_url}{path}", params={k: v for k, v in (params or {}).items()
                                                                       if v is not None},
                                    headers={"Authorization": f"Bearer {self.token}"} if self.token else {})
        except httpx.HTTPError as e:
            raise FinanceUnavailable(f"app di finanza non raggiungibile ({type(e).__name__})") from e
        if r.status_code in (401, 403):
            raise FinanceUnavailable("token dell'app di finanza non valido")
        if r.status_code >= 400:
            raise FinanceUnavailable(f"l'app di finanza ha risposto {r.status_code}")
        return r.json()

    async def summary(self, month: str) -> dict:
        return await self._get("/summary", {"month": month})

    async def transactions(self, date_from: str, date_to: str, category: str | None = None, q: str | None = None,
                           limit: int = 50) -> list[dict]:
        return (await self._get("/transactions", {"from": date_from, "to": date_to, "category": category, "q": q,
                                                  "limit": limit})).get("items", [])

    async def subscriptions(self) -> list[dict]:
        return (await self._get("/subscriptions")).get("items", [])

    async def upcoming(self, days: int = 30) -> list[dict]:
        return (await self._get("/upcoming", {"days": days})).get("items", [])

    async def aclose(self) -> None:
        await self.http.aclose()


PERIOD_IT = {"weekly": "a settimana", "monthly": "al mese", "quarterly": "a trimestre", "yearly": "all'anno"}


def eur(x: Any, cur: str = "EUR") -> str:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'-' if v < 0 else ''}{s} {'€' if cur == 'EUR' else cur}"


# ---------------------------------------------------------------------------
# Tool (sola lettura)
# ---------------------------------------------------------------------------
_finance: FinanceClient | None = None


def configure(client: FinanceClient | None) -> None:
    global _finance
    _finance = client


def _check() -> str | None:
    t = _turn()
    if _finance is None or not _finance.enabled:
        return ("L'app di finanza non è ancora collegata ad Alfred: serve l'API di sola lettura descritta in "
                "docs/finance_api.yaml e FINANCE_API_URL nel .env.")
    if not _finance.can_see(t.user_id):
        return "Le finanze non sono condivise con questo utente: non posso mostrarle."
    return None


def _today() -> date:
    return datetime.now(ZoneInfo(_turn().tz)).date()


@tool
async def finance_summary(month: str | None = None) -> str:
    """Riepilogo di un mese (yyyy-MM; default il mese corrente): entrate, uscite, saldo, spese per categoria
    e budget."""
    if (err := _check()):
        return err
    month = month or _today().strftime("%Y-%m")
    try:
        s = await _finance.summary(month)
    except FinanceUnavailable as e:
        return f"Finanze non disponibili: {e}."
    cur = s.get("currency", "EUR")
    lines = [f"Mese {s.get('month', month)}: entrate {eur(s.get('income'), cur)}, uscite {eur(s.get('expenses'), cur)}, "
             f"saldo {eur(s.get('balance'), cur)}."]
    cats = sorted(s.get("by_category") or [], key=lambda c: float(c.get("amount") or 0))
    if cats:
        lines.append("Per categoria: " + "; ".join(f"{c['category']} {eur(c['amount'], cur)}" for c in cats[:10]))
    for b in s.get("budgets") or []:
        try:
            pct = round(100 * abs(float(b["spent"])) / float(b["limit"]))
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        lines.append(f"Budget {b['category']}: {eur(abs(float(b['spent'])), cur)} su {eur(b['limit'], cur)} ({pct}%)")
    return "\n".join(lines)


class TxInput(BaseModel):
    date_from: str | None = Field(default=None, description="Dal giorno yyyy-MM-dd (default: 30 giorni fa)")
    date_to: str | None = Field(default=None, description="Al giorno yyyy-MM-dd (default: oggi)")
    category: str | None = Field(default=None, description="Categoria, es. 'Spesa', 'Ristoranti'")
    q: str | None = Field(default=None, description="Testo da cercare nella descrizione/esercente")
    limit: int = Field(default=30, description="Massimo 100")


@tool(args_schema=TxInput)
async def finance_transactions(date_from: str | None = None, date_to: str | None = None, category: str | None = None,
                               q: str | None = None, limit: int = 30) -> str:
    """Movimenti in un periodo, con filtri per categoria o testo."""
    if (err := _check()):
        return err
    today = _today()
    d1 = date_from or (today - timedelta(days=30)).isoformat()
    d2 = date_to or today.isoformat()
    try:
        items = await _finance.transactions(d1, d2, category, q, min(limit, 100))
    except FinanceUnavailable as e:
        return f"Finanze non disponibili: {e}."
    if not items:
        return f"Nessun movimento dal {d1} al {d2}" + (f" per '{q or category}'" if q or category else "") + "."
    total = sum(float(i.get("amount") or 0) for i in items)
    lines = [f"{len(items)} movimenti dal {d1} al {d2} (totale {eur(total)}):"]
    for i in items:
        lines.append(f"- {i.get('date')} · {eur(i.get('amount'), i.get('currency', 'EUR'))} · "
                     f"{i.get('merchant') or i.get('description')} · {i.get('category') or ''}".rstrip(" ·"))
    return "\n".join(lines)


@tool
async def finance_subscriptions() -> str:
    """Abbonamenti attivi con importo, frequenza e prossimo addebito (e il costo annuo totale)."""
    if (err := _check()):
        return err
    try:
        items = await _finance.subscriptions()
    except FinanceUnavailable as e:
        return f"Finanze non disponibili: {e}."
    if not items:
        return "Nessun abbonamento registrato."
    per_year = {"weekly": 52, "monthly": 12, "quarterly": 4, "yearly": 1}
    yearly = sum(abs(float(s.get("amount") or 0)) * per_year.get(s.get("period", "monthly"), 12) for s in items)
    lines = [f"{len(items)} abbonamenti, circa {eur(yearly)} l'anno:"]
    for s in sorted(items, key=lambda x: x.get("next_charge") or "9999"):
        period = PERIOD_IT.get(s.get("period"), "")
        lines.append(f"- {s.get('name')} · {eur(abs(float(s.get('amount') or 0)), s.get('currency', 'EUR'))} {period}"
                     + (f" · prossimo addebito {s['next_charge']}" if s.get("next_charge") else ""))
    return "\n".join(lines)


@tool
async def finance_upcoming(days: int = 30) -> str:
    """Pagamenti in arrivo nei prossimi giorni: bollette, rate, tasse, abbonamenti."""
    if (err := _check()):
        return err
    try:
        items = await _finance.upcoming(min(max(days, 1), 120))
    except FinanceUnavailable as e:
        return f"Finanze non disponibili: {e}."
    items = [i for i in items if not i.get("paid")]
    if not items:
        return f"Nessun pagamento in arrivo nei prossimi {days} giorni."
    total = sum(abs(float(i.get("amount") or 0)) for i in items)
    lines = [f"Pagamenti nei prossimi {days} giorni (totale {eur(total)}):"]
    for i in sorted(items, key=lambda x: x.get("due_date") or ""):
        lines.append(f"- {i.get('due_date')} · {i.get('title')} · {eur(abs(float(i.get('amount') or 0)))} "
                     f"[{i.get('kind', 'altro')}]")
    return "\n".join(lines)


FINANCE_TOOLS = [finance_summary, finance_transactions, finance_subscriptions, finance_upcoming]
