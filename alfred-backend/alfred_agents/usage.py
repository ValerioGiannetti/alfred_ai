"""Contatore dei consumi AI: token e secondi per agente, modello e fornitore, con il costo stimato.

Ogni chiamata a un modello passa da `METER` (callback di LangChain attaccato ai client Groq e OpenAI-compatibili):
- Groq: costo = token in ingresso × prezzo + token in uscita × prezzo (listino in PRICES, sovrascrivibile con
  USAGE_PRICES nel .env);
- endpoint nostro (vLLM su RunPod Serverless o GPU in casa): costo = secondi di GPU × prezzo orario
  (LOCAL_LLM_GPU_HOURLY). RunPod fattura anche l'attesa dopo la risposta (idle timeout, LOCAL_LLM_IDLE_S) e il
  caricamento a freddo: il primo è aggiunto a ogni "raffica" di chiamate, il secondo è già dentro la durata misurata
  della prima chiamata. È una stima prudente: il conto vero è nella console di RunPod.

I dati stanno nella tabella `ai_usage` (un rigo per giorno × utente × agente × fornitore × modello) e si leggono con
`report()`: per agente, per fornitore, totale e proiezione sui 30 giorni.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler

log = logging.getLogger(__name__)

# $ per milione di token (ingresso, uscita). Listino Groq al 1° dicembre 2026; aggiornabile con USAGE_PRICES.
PRICES: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-120b": (0.33, 0.71),
    "openai/gpt-oss-20b": (0.17, 0.36),
    "qwen/qwen3-32b": (0.29, 0.59),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "meta-llama/llama-4-scout-17b-16e-instruct": (0.11, 0.34),
    "moonshotai/kimi-k2-instruct-0905": (1.00, 3.00),
    # riserva Cerebras (fallback.py), listino pay-as-you-go di novembre 2026
    "qwen-3.8-27b": (0.99, 1.49),
    "gpt-oss-120b": (0.35, 0.75),
}
DEFAULT_PRICE = (0.33, 0.71)

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_usage (
  day TEXT NOT NULL, user_id TEXT NOT NULL, agent TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
  calls INTEGER NOT NULL DEFAULT 0, errors INTEGER NOT NULL DEFAULT 0,
  tokens_in INTEGER NOT NULL DEFAULT 0, tokens_out INTEGER NOT NULL DEFAULT 0,
  seconds REAL NOT NULL DEFAULT 0, billed_seconds REAL NOT NULL DEFAULT 0, cost REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (day, user_id, agent, provider, model));
"""


def _prices() -> dict[str, tuple[float, float]]:
    p = dict(PRICES)
    raw = os.getenv("USAGE_PRICES", "").strip()
    if raw:
        try:
            for k, v in json.loads(raw).items():
                p[k] = (float(v[0]), float(v[1]))
        except (ValueError, TypeError, IndexError):
            log.warning("USAGE_PRICES non valido: atteso {\"modello\": [ingresso, uscita]}")
    return p


def token_cost(model: str, tokens_in: int, tokens_out: int, prices: dict | None = None) -> tuple[float, bool]:
    """(costo in $, prezzo noto?)"""
    prices = prices or _prices()
    known = model in prices
    pi, po = prices.get(model, DEFAULT_PRICE)
    return (tokens_in * pi + tokens_out * po) / 1_000_000, known


def _user() -> str:
    try:
        from .tools import current_turn
        t = current_turn.get(None)
        return t.user_id if t is not None else "sistema"
    except Exception:  # noqa: BLE001
        return "sistema"


def _agent(metadata: dict) -> str:
    for k in ("agent", "lc_agent_name"):
        if metadata.get(k):
            return str(metadata[k])
    ns = str(metadata.get("checkpoint_ns") or metadata.get("langgraph_checkpoint_ns") or "")
    if ns:
        first = ns.split("|")[0].split(":")[0]
        if first and first not in ("model", "tools", "agent"):
            return first
    return str(metadata.get("langgraph_node") or "altro")


class UsageMeter(AsyncCallbackHandler):
    """Callback di LangChain: misura durata e token di ogni chiamata e li somma nel database."""

    raise_error = False
    run_inline = True

    def __init__(self) -> None:
        self.db = None
        self._runs: dict[UUID, tuple[float, dict, str]] = {}
        self._last_local_end = 0.0
        self.enabled = os.getenv("USAGE_METER", "on").lower() not in ("0", "off", "false", "no")

    async def setup(self, db) -> None:
        self.db = db
        await db.executescript(SCHEMA)
        await db.commit()

    # ---------------------------------------------------------------- callback

    async def on_chat_model_start(self, serialized: dict, messages, *, run_id: UUID, metadata: dict | None = None,
                                  **kwargs: Any) -> None:
        if self.enabled:
            self._runs[run_id] = (time.monotonic(), dict(metadata or {}), _user())

    async def on_llm_start(self, serialized: dict, prompts, *, run_id: UUID, metadata: dict | None = None,
                           **kwargs: Any) -> None:
        if self.enabled and run_id not in self._runs:
            self._runs[run_id] = (time.monotonic(), dict(metadata or {}), _user())

    async def on_llm_end(self, response, *, run_id: UUID, **kwargs: Any) -> None:
        started = self._runs.pop(run_id, None)
        if started is None:
            return
        t0, meta, uid = started
        tin = tout = 0
        model = str(meta.get("ls_model_name") or "")
        try:
            for gens in response.generations:
                for g in gens:
                    um = getattr(getattr(g, "message", None), "usage_metadata", None) or {}
                    tin += int(um.get("input_tokens") or 0)
                    tout += int(um.get("output_tokens") or 0)
                    rm = getattr(getattr(g, "message", None), "response_metadata", None) or {}
                    model = model or str(rm.get("model_name") or "")
            if not (tin or tout):
                tu = (response.llm_output or {}).get("token_usage") or {}
                tin, tout = int(tu.get("prompt_tokens") or 0), int(tu.get("completion_tokens") or 0)
        except Exception:  # noqa: BLE001
            log.debug("Token non letti", exc_info=True)
        await self.record(uid, meta, model, tin, tout, time.monotonic() - t0, error=False)

    async def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        started = self._runs.pop(run_id, None)
        if started is None:
            return
        t0, meta, uid = started
        await self.record(uid, meta, str(meta.get("ls_model_name") or ""), 0, 0, time.monotonic() - t0, error=True)

    # ---------------------------------------------------------------- archivio

    async def record(self, uid: str, meta: dict, model: str, tin: int, tout: int, seconds: float,
                     error: bool = False) -> None:
        if self.db is None:
            return
        provider = str(meta.get("provider") or meta.get("ls_provider") or "groq")
        local = provider == "locale"
        agent = _agent(meta)
        model = model or "?"
        if local:
            # RunPod fattura anche l'attesa dopo la risposta: la si conta una volta per "raffica" di chiamate
            idle = float(os.getenv("LOCAL_LLM_IDLE_S", "5"))
            now = time.monotonic()
            gap = now - seconds - self._last_local_end if self._last_local_end else 1e9
            billed = seconds + (idle if gap > idle else max(0.0, gap))
            self._last_local_end = now
            cost = billed * float(os.getenv("LOCAL_LLM_GPU_HOURLY", "1.22")) / 3600
        else:
            billed = 0.0
            cost, _ = token_cost(model, tin, tout)
        day = datetime.now().strftime("%Y-%m-%d")
        try:
            await self.db.execute(
                "INSERT INTO ai_usage(day,user_id,agent,provider,model,calls,errors,tokens_in,tokens_out,seconds,"
                "billed_seconds,cost) VALUES(?,?,?,?,?,1,?,?,?,?,?,?) ON CONFLICT(day,user_id,agent,provider,model) "
                "DO UPDATE SET calls=calls+1, errors=errors+excluded.errors, tokens_in=tokens_in+excluded.tokens_in, "
                "tokens_out=tokens_out+excluded.tokens_out, seconds=seconds+excluded.seconds, "
                "billed_seconds=billed_seconds+excluded.billed_seconds, cost=cost+excluded.cost",
                (day, uid, agent, provider, model, int(error), tin, tout, round(seconds, 3), round(billed, 3), cost))
            await self.db.commit()
        except Exception:  # noqa: BLE001 - il contatore non deve mai rompere una risposta
            log.debug("Consumo non registrato", exc_info=True)

    async def report(self, days: int = 30, user_id: str | None = None) -> dict:
        """Consumi degli ultimi `days` giorni (oggi compreso): totali, per agente, per fornitore, per giorno."""
        if self.db is None:
            return {"days": days, "total": 0.0}
        since = (datetime.now() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
        where, args = "day >= ?", [since]
        if user_id:
            where += " AND user_id = ?"
            args.append(user_id)

        async def rows(group: str) -> list[dict]:
            c = await self.db.execute(
                f"SELECT {group}, SUM(calls), SUM(errors), SUM(tokens_in), SUM(tokens_out), SUM(seconds), "
                f"SUM(billed_seconds), SUM(cost) FROM ai_usage WHERE {where} GROUP BY {group} ORDER BY SUM(cost) DESC",
                args)
            keys = group.split(", ")
            out = []
            for r in await c.fetchall():
                d = dict(zip(keys, r[:len(keys)]))
                n = len(keys)
                d.update(calls=r[n], errors=r[n + 1], tokensIn=r[n + 2], tokensOut=r[n + 3],
                         seconds=round(r[n + 4] or 0, 1), gpuSeconds=round(r[n + 5] or 0, 1),
                         cost=round(r[n + 6] or 0, 6))
                out.append(d)
            return out
        by_agent = await rows("agent")
        by_provider = await rows("provider, model")
        by_day = await rows("day")
        by_user = await rows("user_id") if not user_id else []
        total = round(sum(r["cost"] for r in by_agent), 6)
        active_days = max(1, len(by_day))
        c = await self.db.execute("SELECT MIN(day) FROM ai_usage")
        first = (await c.fetchone())[0]
        span = days if first and first <= since else active_days
        prices = _prices()
        unknown = sorted({r["model"] for r in by_provider if r["provider"] != "locale" and r["model"] not in prices})
        return {
            "days": days, "total": total, "perMonth": round(total / max(1, span) * 30, 2),
            "calls": sum(r["calls"] for r in by_agent),
            "tokensIn": sum(r["tokensIn"] for r in by_agent), "tokensOut": sum(r["tokensOut"] for r in by_agent),
            "gpuSeconds": round(sum(r["gpuSeconds"] for r in by_agent), 1),
            "byAgent": by_agent, "byProvider": by_provider, "byDay": sorted(by_day, key=lambda r: r["day"]),
            "byUser": by_user, "unknownPrices": unknown,
            "note": ("Groq: token × listino; endpoint nostro: secondi di GPU × prezzo orario, attesa dopo la "
                     "risposta compresa. Stime: il conto vero è nelle console dei fornitori."),
        }


METER = UsageMeter()


def text_report(r: dict, labels: dict[str, str] | None = None) -> str:
    """Riassunto leggibile (per l'assistente e per i log)."""
    labels = labels or {}
    if not r.get("calls"):
        return f"Nessun consumo registrato negli ultimi {r.get('days')} giorni."
    lines = [f"Ultimi {r['days']} giorni: {r['total']:.2f} $ ({r['calls']} chiamate, "
             f"{r['tokensIn'] / 1e6:.1f} M token in ingresso, {r['tokensOut'] / 1e6:.2f} M in uscita"
             + (f", {r['gpuSeconds'] / 60:.0f} min di GPU" if r.get("gpuSeconds") else "")
             + f"). Proiezione: circa {r['perMonth']:.2f} $ al mese."]
    lines.append("Per agente: " + "; ".join(
        f"{labels.get(a['agent'], a['agent'])} {a['cost']:.2f} $ ({a['calls']})" for a in r["byAgent"][:8]))
    lines.append("Per modello: " + "; ".join(
        f"{p['provider']}/{p['model']} {p['cost']:.2f} $" for p in r["byProvider"][:6]))
    if r.get("unknownPrices"):
        lines.append("Prezzo non in listino (stimato come gpt-oss-120b): " + ", ".join(r["unknownPrices"]))
    return "\n".join(lines)


def meter(agent: str | None = None, provider: str | None = None) -> dict:
    """Argomenti per i costruttori dei client (ChatGroq, ChatOpenAI): contatore e, se serve, agente/fornitore."""
    md = {k: v for k, v in (("agent", agent), ("provider", provider)) if v}
    return {"callbacks": [METER], "metadata": md} if md else {"callbacks": [METER]}


def _labels() -> dict[str, str]:
    return _LABELS


_LABELS: dict[str, str] = {}


def set_labels(labels: dict[str, str]) -> None:
    _LABELS.clear()
    _LABELS.update(labels)


from langchain_core.tools import tool  # noqa: E402


@tool
async def ai_costs(days: int = 30, only_me: bool = False) -> str:
    """Quanto costa Alfred: consumi dei modelli AI (Groq ed endpoint nostro su GPU/RunPod) negli ultimi giorni, per
    agente e per modello, con la proiezione al mese. Usalo quando l'utente chiede spese, costi, token o consumi."""
    uid = _user() if only_me else None
    r = await METER.report(max(1, min(days, 365)), uid)
    return text_report(r, _labels())
