"""Seconda entrata: dal tuo profilo alle idee in classifica, al piano di 30 giorni, ai guadagni del mese.

- `entrata_profilo`: competenze, ore a settimana, budget, rischio accettato, obiettivo mensile, vincoli;
- `entrata_valuta`: il modello propone le idee con le sue stime (prezzo, ore per unità, unità realistiche al mese,
  spesa iniziale, settimane al primo euro, rischio, quanto usano le tue competenze), e il CODICE fa i conti e la
  classifica (`evaluate`): guadagno al mese limitato dalle tue ore, euro all'ora, budget, rischio, velocità.
  Così i numeri non sono inventati a sentimento e la classifica è ripetibile;
- `entrata_scegli`: l'idea scelta diventa la tua seconda entrata; il piano di 30 giorni si crea come obiettivo
  (goal_create, con un test veloce prima di spendere);
- `entrata_guadagno` / `entrata_andamento`: incassi e ore, mese per mese; `verdict` dice se sta funzionando
  (euro all'ora, distanza dall'obiettivo, tendenza) e quando conviene cambiare;
- briefing: il primo del mese, il riassunto del mese prima.
"""
from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field

SCHEMA = """
CREATE TABLE IF NOT EXISTS income_profile (
  user_id TEXT PRIMARY KEY, skills TEXT NOT NULL DEFAULT '[]', hours_week REAL NOT NULL, budget REAL NOT NULL,
  risk TEXT NOT NULL, goal_month REAL NOT NULL, notes TEXT NOT NULL DEFAULT '', updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS income_ideas (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '', data TEXT NOT NULL, monthly REAL NOT NULL, eur_hour REAL NOT NULL,
  score INTEGER NOT NULL, why TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'proposta',
  created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS income_ideas_u ON income_ideas(user_id, status);
CREATE TABLE IF NOT EXISTS income_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, idea_id INTEGER, day TEXT NOT NULL,
  amount REAL NOT NULL, hours REAL NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS income_log_u ON income_log(user_id, day);
"""
RISK = {"basso": 0, "medio": 1, "alto": 2}
WEEKS_PER_MONTH = 4.33
GOOD_EUR_HOUR = 40          # sopra, il tempo è pagato bene per un'entrata extra (riferimento, non legge)
MIN_EUR_HOUR = 12


def _tz():
    from zoneinfo import ZoneInfo
    return ZoneInfo(os.getenv("ALFRED_TZ", "Europe/Rome"))


def evaluate(idea: dict, profile: dict) -> dict:
    """Conti e punteggio di un'idea sul tuo profilo. Ritorna monthly, hours_month, eur_hour, score 0-100, why."""
    price = max(0.0, float(idea["price"]))
    hpu = max(0.0, float(idea["hours_per_unit"]))
    units = max(0.0, float(idea["units_month"]))
    capacity = profile["hours_week"] * WEEKS_PER_MONTH
    fixed = max(0.0, float(idea.get("fixed_hours_month", 0)))
    why: list[str] = []
    if hpu > 0:
        max_units = max(0.0, (capacity - fixed) / hpu)
        if units > max_units:
            why.append(f"con {profile['hours_week']:g} ore a settimana arrivi a {max_units:.0f} unità al mese, "
                       f"non {units:g}")
            units = max_units
    monthly = price * units - float(idea.get("monthly_costs", 0))
    hours_month = units * hpu + fixed
    eur_hour = monthly / hours_month if hours_month > 0 else monthly
    goal = max(1.0, profile["goal_month"])
    s_income = min(monthly / goal, 1.0) * 35
    s_hour = min(max(eur_hour, 0) / GOOD_EUR_HOUR, 1.0) * 20
    weeks = float(idea["weeks_to_first_euro"])
    s_speed = 15 if weeks <= 2 else 10 if weeks <= 6 else 5 if weeks <= 12 else 0
    fit = min(max(float(idea.get("skills_fit", 0.5)), 0.0), 1.0)
    s_fit = fit * 20
    score = s_income + s_hour + s_speed + s_fit + 10
    if idea["startup_cost"] > profile["budget"]:
        score -= 25
        why.append(f"serve più del tuo budget ({idea['startup_cost']:.0f} € contro {profile['budget']:.0f} €)")
    gap = RISK[idea["risk"]] - RISK[profile["risk"]]
    if gap > 0:
        score -= 15 * gap
        why.append(f"rischio {idea['risk']}, più di quello che accetti ({profile['risk']})")
    if 0 < eur_hour < MIN_EUR_HOUR:
        why.append(f"pagato poco: {eur_hour:.0f} € l'ora")
    if monthly >= goal:
        why.insert(0, f"raggiunge l'obiettivo di {goal:.0f} € al mese")
    elif monthly > 0:
        why.insert(0, f"arriva al {monthly / goal:.0%} dell'obiettivo")
    if weeks <= 2:
        why.append("primo incasso in poche settimane")
    if fit >= 0.8:
        why.append("usa bene le tue competenze")
    return {"monthly": round(monthly, 2), "hours_month": round(hours_month, 1), "eur_hour": round(eur_hour, 2),
            "units": round(units, 1), "score": int(max(0, min(100, round(score)))), "why": why}


def verdict(months: list[dict], goal: float) -> str:
    """Dai mesi registrati (dal più vecchio) un giudizio semplice e onesto."""
    if not months:
        return "Nessun incasso registrato: dimmelo quando incassi, anche poco, e quante ore ci hai messo."
    last = months[-1]
    eh = last["amount"] / last["hours"] if last["hours"] else None
    out = []
    if last["amount"] >= goal:
        out.append("obiettivo raggiunto")
    else:
        out.append(f"al {last['amount'] / max(goal, 1):.0%} dell'obiettivo")
    if eh is not None:
        out.append(f"{eh:.0f} € l'ora" + (" — poco per il tempo che ci metti" if eh < MIN_EUR_HOUR else ""))
    if len(months) >= 3:
        a, b, c = (m["amount"] for m in months[-3:])
        if c > b > a:
            out.append("in crescita da tre mesi: continua")
        elif c < b < a:
            out.append("in calo da tre mesi: è il momento di capire perché o di cambiare idea")
        elif c < goal * 0.25:
            out.append("dopo tre mesi ancora lontano dall'obiettivo: valuta di cambiare idea o canale")
    return "; ".join(out)


class IncomeStore:
    def __init__(self, db, clock: Callable[[], float] = time.time):
        self.db, self.clock = db, clock

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    async def profile(self, uid: str) -> dict | None:
        cur = await self.db.execute("SELECT skills, hours_week, budget, risk, goal_month, notes FROM income_profile "
                                    "WHERE user_id=?", (uid,))
        r = await cur.fetchone()
        if not r:
            return None
        return {"skills": json.loads(r[0]), "hours_week": r[1], "budget": r[2], "risk": r[3], "goal_month": r[4],
                "notes": r[5]}

    async def set_profile(self, uid: str, p: dict) -> None:
        await self.db.execute(
            "INSERT INTO income_profile(user_id, skills, hours_week, budget, risk, goal_month, notes, updated) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET skills=excluded.skills, "
            "hours_week=excluded.hours_week, budget=excluded.budget, risk=excluded.risk, "
            "goal_month=excluded.goal_month, notes=excluded.notes, updated=excluded.updated",
            (uid, json.dumps(p["skills"], ensure_ascii=False), p["hours_week"], p["budget"], p["risk"],
             p["goal_month"], p.get("notes", ""), int(self.clock())))
        await self.db.commit()

    async def replace_ideas(self, uid: str, ideas: list[dict]) -> list[dict]:
        """Le proposte nuove prendono il posto delle vecchie non scelte."""
        await self.db.execute("DELETE FROM income_ideas WHERE user_id=? AND status='proposta'", (uid,))
        out = []
        for it in ideas:
            cur = await self.db.execute(
                "INSERT INTO income_ideas(user_id, title, kind, description, data, monthly, eur_hour, score, why, "
                "created) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (uid, it["title"][:100], it["kind"], it.get("description", "")[:600], json.dumps(it["data"]),
                 it["eval"]["monthly"], it["eval"]["eur_hour"], it["eval"]["score"],
                 json.dumps(it["eval"]["why"], ensure_ascii=False), int(self.clock())))
            out.append({**it, "id": int(cur.lastrowid)})
        await self.db.commit()
        return out

    async def ideas(self, uid: str, status: str | None = None) -> list[dict]:
        q = "SELECT id, title, kind, description, data, monthly, eur_hour, score, why, status FROM income_ideas " \
            "WHERE user_id=?" + (" AND status=?" if status else "") + " ORDER BY status='scelta' DESC, score DESC"
        cur = await self.db.execute(q, (uid, status) if status else (uid,))
        return [{"id": r[0], "title": r[1], "kind": r[2], "description": r[3], "data": json.loads(r[4]),
                 "monthly": r[5], "eur_hour": r[6], "score": r[7], "why": json.loads(r[8]), "status": r[9]}
                for r in await cur.fetchall()]

    async def choose(self, uid: str, iid: int) -> dict | None:
        cur = await self.db.execute("SELECT 1 FROM income_ideas WHERE id=? AND user_id=?", (iid, uid))
        if not await cur.fetchone():
            return None
        await self.db.execute("UPDATE income_ideas SET status='scartata' WHERE user_id=? AND status='scelta'", (uid,))
        await self.db.execute("UPDATE income_ideas SET status='scelta' WHERE id=?", (iid,))
        await self.db.commit()
        return next(i for i in await self.ideas(uid) if i["id"] == iid)

    async def log(self, uid: str, amount: float, hours: float, note: str, day: str) -> int:
        chosen = await self.ideas(uid, "scelta")
        cur = await self.db.execute(
            "INSERT INTO income_log(user_id, idea_id, day, amount, hours, note, created) VALUES (?,?,?,?,?,?,?)",
            (uid, chosen[0]["id"] if chosen else None, day, amount, hours, note[:200], int(self.clock())))
        await self.db.commit()
        return int(cur.lastrowid)

    async def months(self, uid: str, n: int = 12) -> list[dict]:
        cur = await self.db.execute(
            "SELECT substr(day,1,7) m, SUM(amount), SUM(hours), COUNT(*) FROM income_log WHERE user_id=? "
            "GROUP BY m ORDER BY m DESC LIMIT ?", (uid, n))
        rows = [{"month": m, "amount": round(a, 2), "hours": round(h, 1), "entries": c}
                for m, a, h, c in await cur.fetchall()]
        return list(reversed(rows))

    async def briefing(self, uid: str, today: date | None = None) -> str | None:
        """Il primo del mese: com'è andato il mese prima."""
        today = today or datetime.fromtimestamp(self.clock(), _tz()).date()
        if today.day != 1:
            return None
        p = await self.profile(uid)
        if p is None:
            return None
        prev = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        ms = [m for m in await self.months(uid, 24) if m["month"] <= prev]
        if not ms or ms[-1]["month"] != prev:
            return "Seconda entrata: nessun incasso registrato il mese scorso (se c'è stato, dimmelo)."
        return f"Seconda entrata, mese scorso: {ms[-1]['amount']:.0f} € — " + verdict(ms, p["goal_month"])

    async def app_data(self, uid: str) -> dict:
        p = await self.profile(uid)
        ms = await self.months(uid, 12)
        return {"profile": p and {"hoursWeek": p["hours_week"], "budget": p["budget"], "risk": p["risk"],
                                  "goalMonth": p["goal_month"], "skills": p["skills"]},
                "ideas": [{"id": i["id"], "title": i["title"], "kind": i["kind"], "monthly": i["monthly"],
                           "eurHour": i["eur_hour"], "score": i["score"], "why": i["why"], "status": i["status"],
                           "weeksToFirst": i["data"].get("weeks_to_first_euro")} for i in await self.ideas(uid)
                          if i["status"] != "scartata"][:8],
                "months": ms,
                "verdict": verdict(ms, p["goal_month"]) if p and ms else ""}


# ------------------------------------------------------------------ tool (esperto Business)

_store: IncomeStore | None = None
_on_change = None


def configure(store: IncomeStore | None, on_change=None) -> None:
    global _store, _on_change
    _store, _on_change = store, on_change


def _uid() -> str:
    from .tools import _turn
    return _turn().user_id


async def _changed(uid: str) -> None:
    if _on_change is not None:
        await _on_change(uid)


class _ProfIn(BaseModel):
    competenze: list[str] = Field(description="competenze e strumenti, es. ['Python', 'AI', 'Flutter', 'Angular']")
    ore_settimana: float = Field(gt=0, le=60, description="ore a settimana che può dedicarci davvero")
    budget: float = Field(ge=0, description="euro che può investire all'inizio")
    rischio: Literal["basso", "medio", "alto"] = Field(description="quanto rischio accetta")
    obiettivo_mensile: float = Field(gt=0, description="quanto vorrebbe guadagnare in più al mese, in euro")
    vincoli: str = Field(default="", description="es. «niente clienti nel weekend», «solo da remoto», "
                                                 "«contratto da dipendente con clausola di esclusiva»")


@tool(args_schema=_ProfIn)
async def entrata_profilo(competenze: list[str], ore_settimana: float, budget: float, rischio: str,
                          obiettivo_mensile: float, vincoli: str = "") -> str:
    """Salva il profilo per la seconda entrata (competenze, ore, budget, rischio, obiettivo, vincoli)."""
    if _store is None:
        return "Seconda entrata non disponibile."
    uid = _uid()
    await _store.set_profile(uid, {"skills": competenze, "hours_week": ore_settimana, "budget": budget,
                                   "risk": rischio, "goal_month": obiettivo_mensile, "notes": vincoli})
    await _changed(uid)
    return (f"Profilo salvato: {ore_settimana:g} ore/settimana, budget {budget:.0f} €, rischio {rischio}, "
            f"obiettivo {obiettivo_mensile:.0f} €/mese. Ora proponi 5-8 idee adatte e valutale con entrata_valuta.")


class IdeaIn(BaseModel):
    titolo: str
    tipo: Literal["servizio", "prodotto", "contenuti", "saas", "consulenza", "altro"]
    descrizione: str = Field(description="cosa vendi, a chi, come lo trovi (canale)")
    prezzo: float = Field(ge=0, description="prezzo per unità in euro (progetto, ora, abbonamento mensile, copia)")
    unita: str = Field(description="cosa è un'unità: 'progetto', 'ora', 'cliente al mese', 'copia venduta'")
    ore_per_unita: float = Field(ge=0, description="ore di lavoro per unità (0 per un prodotto già fatto)")
    ore_fisse_mese: float = Field(default=0, ge=0, description="ore al mese che servono comunque (marketing, "
                                                              "assistenza, aggiornamenti)")
    unita_al_mese: float = Field(ge=0, description="unità REALISTICHE al mese dopo i primi 3 mesi, non il "
                                                  "caso migliore")
    costi_mese: float = Field(default=0, ge=0, description="costi ricorrenti al mese (strumenti, hosting, pubblicità)")
    spesa_iniziale: float = Field(ge=0)
    settimane_primo_euro: float = Field(ge=0, description="settimane realistiche al primo incasso")
    rischio: Literal["basso", "medio", "alto"]
    uso_competenze: float = Field(ge=0, le=1, description="quanto usa le competenze che ha già (0-1)")
    fonte_prezzi: str = Field(default="", description="da dove viene il prezzo (link o 'stima')")


class _EvalIn(BaseModel):
    idee: list[IdeaIn] = Field(min_length=1, max_length=10)


@tool(args_schema=_EvalIn)
async def entrata_valuta(idee: list) -> str:
    """Fa i conti delle idee sul profilo dell'utente e le mette in classifica (il punteggio lo calcola il codice:
    guadagno al mese limitato dalle sue ore, euro all'ora, budget, rischio, velocità al primo incasso, competenze).
    Prima cerca sul web i prezzi reali dei servizi o prodotti simili."""
    if _store is None:
        return "Seconda entrata non disponibile."
    uid = _uid()
    p = await _store.profile(uid)
    if p is None:
        return "Manca il profilo: chiedi competenze, ore a settimana, budget, rischio e obiettivo, poi entrata_profilo."
    rows = []
    for raw in idee:
        it = raw if isinstance(raw, dict) else raw.model_dump()
        data = {"price": it["prezzo"], "unit": it["unita"], "hours_per_unit": it["ore_per_unita"],
                "fixed_hours_month": it.get("ore_fisse_mese", 0), "units_month": it["unita_al_mese"],
                "monthly_costs": it.get("costi_mese", 0), "startup_cost": it["spesa_iniziale"],
                "weeks_to_first_euro": it["settimane_primo_euro"], "risk": it["rischio"],
                "skills_fit": it["uso_competenze"], "source": it.get("fonte_prezzi", "")}
        rows.append({"title": it["titolo"], "kind": it["tipo"], "description": it["descrizione"], "data": data,
                     "eval": evaluate(data, p)})
    rows.sort(key=lambda r: -r["eval"]["score"])
    saved = await _store.replace_ideas(uid, rows)
    await _changed(uid)
    head = "| # | Idea | Al mese | €/ora | Primo € | Punteggio |\n|---|---|---|---|---|---|"
    body = [f"| {r['id']} | {r['title']} | {r['eval']['monthly']:.0f} € | {r['eval']['eur_hour']:.0f} | "
            f"{r['data']['weeks_to_first_euro']:g} sett. | {r['eval']['score']} |" for r in saved]
    notes = [f"n° {r['id']} {r['title']}: " + "; ".join(r["eval"]["why"]) for r in saved[:3]]
    return (head + "\n" + "\n".join(body) + "\n\nPerché (prime 3):\n" + "\n".join(notes) +
            "\n\nI numeri sono stime: dillo. Proponi la prima, spiega in breve il perché e il test veloce per "
            "verificarla prima di spendere; l'utente sceglie con entrata_scegli.")


class _ChooseIn(BaseModel):
    numero: int


@tool(args_schema=_ChooseIn)
async def entrata_scegli(numero: int) -> str:
    """L'utente sceglie un'idea come sua seconda entrata."""
    if _store is None:
        return "Seconda entrata non disponibile."
    uid = _uid()
    it = await _store.choose(uid, numero)
    if it is None:
        return f"Nessuna idea n° {numero}."
    await _changed(uid)
    return (f"Scelta: «{it['title']}» ({it['monthly']:.0f} €/mese stimati, {it['eur_hour']:.0f} €/ora). Ora "
            "proponi il piano di 30 giorni con goal_create (esperto business): settimana 1 un TEST VELOCE con "
            "soldi veri o quasi (3 clienti pilota, una pagina con lista d'attesa, un'offerta a prezzo di lancio), "
            "settimana 2-3 i primi clienti (se è un servizio, anche trova_lead), settimana 4 bilancio con "
            "entrata_andamento. Se servono spese, prima i conti con conti_startup.")


class _EarnIn(BaseModel):
    importo: float = Field(description="euro incassati (lordi)")
    ore: float = Field(default=0, ge=0, description="ore di lavoro che ci sono volute")
    nota: str = Field(default="", description="es. «sito per la pizzeria Bella»")
    data: str | None = Field(default=None, description="AAAA-MM-GG, se non è oggi")


@tool(args_schema=_EarnIn)
async def entrata_guadagno(importo: float, ore: float = 0, nota: str = "", data: str | None = None) -> str:
    """Registra un incasso della seconda entrata, con le ore («ho preso 300 € per un sito, ci ho messo 10 ore»)."""
    if _store is None:
        return "Seconda entrata non disponibile."
    uid = _uid()
    try:
        day = date.fromisoformat(data).isoformat() if data else datetime.fromtimestamp(_store.clock(), _tz()).date().isoformat()
    except ValueError:
        return "Data non valida: usa AAAA-MM-GG."
    await _store.log(uid, importo, ore, nota, day)
    await _changed(uid)
    ms = await _store.months(uid, 1)
    m = ms[-1] if ms else {"amount": importo, "hours": ore}
    return f"Registrato: {importo:.2f} €" + (f" in {ore:g} ore" if ore else "") + \
        f". Questo mese: {m['amount']:.0f} €" + (f" in {m['hours']:g} ore" if m["hours"] else "") + "."


@tool
async def entrata_andamento() -> str:
    """Come sta andando la seconda entrata: mesi, incassi, ore, euro all'ora, obiettivo, giudizio onesto."""
    if _store is None:
        return "Seconda entrata non disponibile."
    uid = _uid()
    p = await _store.profile(uid)
    ms = await _store.months(uid, 12)
    chosen = await _store.ideas(uid, "scelta")
    out = [f"Idea: {chosen[0]['title']}" if chosen else "Nessuna idea scelta."]
    if p:
        out.append(f"Obiettivo: {p['goal_month']:.0f} €/mese con {p['hours_week']:g} ore/settimana.")
    for m in ms:
        eh = f", {m['amount'] / m['hours']:.0f} €/ora" if m["hours"] else ""
        out.append(f"- {m['month']}: {m['amount']:.0f} € in {m['hours']:g} ore{eh}")
    out.append("Giudizio: " + verdict(ms, p["goal_month"] if p else 1))
    return "\n".join(out)


INCOME_TOOLS = [entrata_profilo, entrata_valuta, entrata_scegli, entrata_guadagno, entrata_andamento]
