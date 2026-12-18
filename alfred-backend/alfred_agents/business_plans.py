"""Piani di business salvati: la sezione «Business» dell'app, il PDF del report e la copia su Drive.

Prima i conti di `conti_startup` vivevano solo in un messaggio di chat (illeggibili e persi quando la chat scorre).
Ora l'esperto Business, a fine analisi, chiama `salva_piano_business(titolo, sintesi)`:
- la **sintesi** (il ragionamento, i consigli, i rischi) la scrive il modello;
- i **numeri** NO: si salvano le ipotesi dell'ultimo `conti_startup` dello stesso turno (Turn.business_calc) e le
  tabelle si ricalcolano dal codice (business.scenarios) ogni volta che si mostrano o si stampano;
- stesso progetto (titolo o `progetto`) → versione successiva, così si confrontano le ipotesi.

Il piano compare in chat come card (Turn.business_plan → `business.card`), nella sezione Business
(`business.request|get|update`) e come PDF (`GET /files/business/{id}.pdf`, business_pdf.py). Con Google
collegato si salva anche su Drive in Alfred/Business (`op: drive`). Non è consulenza finanziaria.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict
from datetime import datetime

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .business import Assumptions, _eur, scenarios

SCHEMA = """
CREATE TABLE IF NOT EXISTS business_plans (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, project TEXT NOT NULL, version INTEGER NOT NULL,
  title TEXT NOT NULL, created INTEGER NOT NULL, summary TEXT NOT NULL, assumptions TEXT NOT NULL,
  drive_id TEXT);
CREATE INDEX IF NOT EXISTS business_plans_user ON business_plans(user_id, created);
"""
NOTE = ("Numeri calcolati dal codice a partire dalle ipotesi indicate: valgono quanto le ipotesi. "
        "Non è consulenza finanziaria.")


def project_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "piano"


def assumptions_of(r: dict) -> Assumptions:
    return Assumptions(**json.loads(r["assumptions"]))


def key_numbers(a: Assumptions) -> dict:
    b = scenarios(a)["base"]
    return {"cassa_necessaria": b["cassa_necessaria"], "mese_rientro": b["mese_rientro"],
            "pareggio": b["pareggio_unita_mese"], "margine_pct": b["margine_pct"]}


def tables_md(a: Assumptions) -> str:
    """Le tabelle del piano in markdown: ipotesi, metriche, mese per mese, scenari. Tutto dal codice."""
    sc = scenarios(a)
    b = sc["base"]
    unit = "cliente/mese" if a.subscription else "unità"
    who = "clienti" if a.subscription else "unità"
    out = ["## Ipotesi", "", "| Voce | Valore |", "|---|---|",
           f"| {'Canone mensile' if a.subscription else 'Prezzo'} (IVA esclusa) | {_eur(a.price)} |",
           f"| Costo variabile per {unit} | {_eur(a.unit_cost)} |",
           f"| Costi fissi al mese | {_eur(a.fixed_monthly)} |",
           f"| Spese iniziali | {_eur(a.startup_cost)} |",
           f"| {'Nuovi clienti' if a.subscription else 'Vendite'} il primo mese | {a.units_month1:g} |",
           f"| Crescita mensile | {a.growth_pct:g}% |"]
    if a.cac:
        out.append(f"| Costo per acquisire un cliente | {_eur(a.cac)} |")
    if a.subscription:
        out.append(f"| Clienti persi ogni mese | {a.churn_pct:g}% |")
    out += ["", "## Metriche chiave", "", "| Metrica | Valore |", "|---|---|",
            f"| Margine per {unit} | {_eur(b['margine_unita'])} ({b['margine_pct']:g}%) |",
            "| Pareggio dei costi fissi | " + (f"{b['pareggio_unita_mese']:g} {who} al mese"
                                              if b["pareggio_unita_mese"] is not None else "mai: il prezzo non copre il "
                                              "costo variabile") + " |",
            f"| Cassa necessaria | **{_eur(b['cassa_necessaria'])}** (punto più basso al mese "
            f"{b['mese_cassa_minima']}) |",
            "| Rientro dell'investimento | " + (f"**mese {b['mese_rientro']}**" if b["mese_rientro"]
                                                else f"non entro {a.months} mesi") + " |"]
    if "ltv" in b:
        out.append(f"| Valore del cliente (LTV) | {_eur(b['ltv'])} in {b['durata_cliente_mesi']:g} mesi |")
        if b.get("ltv_su_cac"):
            out.append(f"| LTV / CAC | {b['ltv_su_cac']:g} (sano se ≥ 3) |")
    out += ["", "## Mese per mese", "", f"| Mese | {who.capitalize()} | Ricavi | Costi | Utile | Cassa |",
            "|---|---|---|---|---|---|"]
    out += [f"| {r['mese']} | {r['unita']:g} | {_eur(r['ricavi'])} | {_eur(r['costi'])} | {_eur(r['utile'])} | "
            f"{_eur(r['cassa'])} |" for r in b["mesi"]]
    out += ["", "## Se va peggio", "", "| Scenario | Cassa necessaria | Rientro | Pareggio |", "|---|---|---|---|"]
    for name in ("prezzo -10%", "vendite -30%", "costi +20%"):
        s = sc[name]
        out.append(f"| {name.capitalize()} | {_eur(s['cassa_necessaria'])} | "
                   + (f"mese {s['mese_rientro']}" if s["mese_rientro"] else f"oltre {a.months} mesi") + " | "
                   + (f"{s['pareggio_unita_mese']:g} al mese" if s["pareggio_unita_mese"] else "nessuno") + " |")
    return "\n".join(out)


def created_at(r: dict) -> datetime:
    """Data del piano nel fuso di casa (ALFRED_TZ), non in quello del server."""
    import os
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(r["created"] / 1000, ZoneInfo(os.getenv("ALFRED_TZ", "Europe/Rome")))


def full_markdown(r: dict) -> str:
    when = created_at(r).strftime("%d/%m/%Y")
    return (f"# {r['title']}\n\nVersione {r['version']} · {when}\n\n## Sintesi\n\n{r['summary'].strip()}\n\n"
            f"{tables_md(assumptions_of(r))}\n\n---\n\n*{NOTE}*")


class BusinessPlans:
    def __init__(self, db, clock=time.time):
        self.db, self.clock = db, clock

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    async def add(self, uid: str, title: str, summary: str, a: Assumptions, project: str | None = None) -> dict:
        key = project_key(project or title)
        cur = await self.db.execute("SELECT COALESCE(MAX(version),0) FROM business_plans WHERE user_id=? AND project=?",
                                    (uid, key))
        version = (await cur.fetchone())[0] + 1
        cur = await self.db.execute(
            "INSERT INTO business_plans(user_id,project,version,title,created,summary,assumptions) "
            "VALUES(?,?,?,?,?,?,?)",
            (uid, key, version, title.strip()[:120], int(self.clock() * 1000), summary.strip()[:20000],
             json.dumps(asdict(a))))
        await self.db.commit()
        return await self.get(uid, cur.lastrowid)

    async def get(self, uid: str, pid: int) -> dict | None:
        cur = await self.db.execute("SELECT id,project,version,title,created,summary,assumptions,drive_id "
                                    "FROM business_plans WHERE id=? AND user_id=?", (pid, uid))
        row = await cur.fetchone()
        if row is None:
            return None
        return dict(zip(("id", "project", "version", "title", "created", "summary", "assumptions", "drive_id"), row))

    async def list(self, uid: str) -> list[dict]:
        cur = await self.db.execute("SELECT id FROM business_plans WHERE user_id=? ORDER BY created DESC LIMIT 200",
                                    (uid,))
        return [await self.get(uid, r[0]) for r in await cur.fetchall()]

    async def delete(self, uid: str, pid: int) -> bool:
        cur = await self.db.execute("DELETE FROM business_plans WHERE id=? AND user_id=?", (pid, uid))
        await self.db.commit()
        return cur.rowcount > 0

    async def set_drive(self, uid: str, pid: int, drive_id: str) -> None:
        await self.db.execute("UPDATE business_plans SET drive_id=? WHERE id=? AND user_id=?", (drive_id, pid, uid))
        await self.db.commit()

    @staticmethod
    def app_item(r: dict, full: bool = False) -> dict:
        k = key_numbers(assumptions_of(r))
        item = {"id": r["id"], "title": r["title"], "version": r["version"], "project": r["project"],
                "created": r["created"], "cash": k["cassa_necessaria"], "payback": k["mese_rientro"],
                "breakEven": k["pareggio"], "marginPct": k["margine_pct"], "onDrive": bool(r.get("drive_id"))}
        if full:
            item["markdown"] = full_markdown(r)
        return item


# =========================================================================== tool
_plans: BusinessPlans | None = None


def configure(p: BusinessPlans | None) -> None:
    global _plans
    _plans = p


class SaveInput(BaseModel):
    titolo: str = Field(description="Nome dell'idea o del progetto, breve (es. «Consulenza AI per PMI»)")
    sintesi: str = Field(description="La sintesi in markdown: l'idea, cosa dicono i numeri, rischi, prossimi passi. "
                                     "NON ricopiare le tabelle dei conti: si aggiungono da sole dal calcolo")
    progetto: str | None = Field(default=None, description="Se è una nuova versione di un piano già salvato, il suo "
                                                           "nome; vuoto = il titolo")


@tool(args_schema=SaveInput)
async def salva_piano_business(titolo: str, sintesi: str, progetto: str | None = None) -> str:
    """Salva il piano di business nella sezione Business dell'app (leggibile, con PDF e copia su Drive). Usala a
    fine analisi, DOPO conti_startup nello stesso messaggio: le tabelle dei numeri si prendono da quel calcolo.
    Stesso progetto → nuova versione. Se l'utente chiede di salvare un piano di prima, rifai prima conti_startup
    con le stesse ipotesi."""
    from .tools import _turn
    t = _turn()
    if _plans is None:
        return "Il salvataggio dei piani non è attivo su questo server."
    if not t.business_calc:
        return ("Prima calcola i conti con conti_startup (in questo stesso messaggio): il piano salva le tabelle "
                "del calcolo, non numeri scritti a mano.")
    r = await _plans.add(t.user_id, titolo, sintesi, Assumptions(**t.business_calc), progetto)
    t.business_plan = BusinessPlans.app_item(r)
    return (f"Piano salvato: «{r['title']}», versione {r['version']}, nella sezione Business (con PDF). "
            "Dillo all'utente in una frase; non ripetere le tabelle.")


BUSINESS_PLAN_TOOLS = [salva_piano_business]
