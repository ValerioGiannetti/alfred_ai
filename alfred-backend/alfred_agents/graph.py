"""Grafo LangGraph: una decisione di smistamento, esperti in parallelo, nessun ciclo.

    START → route ─┬─(nessun esperto)→ alfred ──────┐
                   └─(Send × N, in parallelo)→ expert ┴→ finish → END

Il grafo "pensa" soltanto: non tocca database né WebSocket. Gli effetti (piani salvati, card, proposte) li
applica la sessione con i risultati del turno.

Cronologia salvata dal checkpointer: solo i messaggi dell'utente e le risposte finali (niente JSON dei piani,
niente output intermedi), tagliata a HISTORY_KEPT messaggi.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, RemoveMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Send

from .brain import Brain, ExpertResult, clean_reply

log = logging.getLogger(__name__)

RESET = {"__reset__": True}


def collect(old: list | None, new: Any) -> list:
    """Reducer dei risultati: si accumulano nel turno (esperti in parallelo) e si azzerano a inizio turno."""
    if new == RESET:
        return []
    return [*(old or []), *(new or [])]


class State(TypedDict, total=False):
    messages: Annotated[list[BaseMessage], add_messages]
    ctx: str                      # contesto comune del turno (data, profilo, abitudini, ricordi)
    domain_ctx: dict[str, str]    # contesto per dominio (programma attuale)
    assignments: list[dict]
    results: Annotated[list[dict], collect]


async def run_assignment(brain: Brain, registry, a: dict, messages: list[BaseMessage], ctx: str,
                         domain_ctx: dict[str, str], expert_timeout: float) -> dict:
    """Un esperto al lavoro su un incarico: nel grafo (in parallelo) e negli ingaggi di Alfred (in background).
    Non solleva mai: un errore o il tempo scaduto diventano un messaggio per l'utente."""
    name = a["expert"]
    skill = registry.skills[name]
    if skill.domain and domain_ctx.get(skill.domain):
        ctx += "\n\n" + domain_ctx[skill.domain]
    from .review import lessons_for
    ctx += lessons_for(name)     # lezioni della revisione notturna approvate dall'utente
    try:
        res = await asyncio.wait_for(brain.run_expert(name, a.get("task", ""), messages, ctx),
                                     timeout=expert_timeout)
    except TimeoutError:
        log.warning("Esperto %s fermato dopo %.0f s", name, expert_timeout)
        res = ExpertResult(name=name, label=skill.label, domain=skill.domain,
                           message=f"La parte di {skill.label.lower()} ci stava mettendo troppo (oltre "
                                   f"{expert_timeout / 60:.0f} minuti) e l'ho fermata. Quello che era già "
                                   "salvato nel progetto resta. Riprova chiedendo una cosa alla volta.",
                           error="Timeout")
    except Exception as e:
        log.exception("Esperto %s fallito", name)
        res = ExpertResult(name=name, label=skill.label, domain=skill.domain,
                           message=f"Non riesco a completare la parte di {skill.label.lower()} in questo momento.",
                           error=type(e).__name__)
    res.message = clean_reply(res.message or "")
    # id del messaggio: lo stesso in cronologia (finish) e nel messaggio all'app (service._deliver)
    return {**res.to_dict(), "id": str(uuid.uuid4())}


def build_graph(brain: Brain, registry, history_kept: int = 60, checkpointer=None, expert_timeout: float = 300):
    async def route(state: State) -> dict:
        try:
            r = await brain.route(state["messages"], state.get("ctx", ""))
            assignments = [a.model_dump() for a in r.assignments]
        except Exception:
            log.exception("Router fallito: risponde Alfred")
            assignments = []
        log.info("[ROUTER] %s", [a["expert"] for a in assignments] or "alfred")
        return {"assignments": assignments}

    def fan_out(state: State):
        if not state.get("assignments"):
            return "alfred"
        return [Send("expert", {"assignment": a, "messages": state["messages"], "ctx": state.get("ctx", ""),
                                "domain_ctx": state.get("domain_ctx") or {}})
                for a in state["assignments"]]

    async def expert(payload: dict) -> dict:
        res = await run_assignment(brain, registry, payload["assignment"], payload["messages"],
                                   payload.get("ctx", ""), payload.get("domain_ctx") or {}, expert_timeout)
        return {"results": [res]}

    async def alfred(state: State) -> dict:
        label = registry.orchestrator.label
        try:
            from .review import lessons_for
            text = await brain.chat(state["messages"], state.get("ctx", "") + lessons_for(registry.orchestrator_name))
        except Exception as e:
            log.exception("Risposta diretta fallita")
            return {"results": [{**ExpertResult(name="alfred", label=label, message="Scusami, ho avuto un problema. "
                                                "Puoi ripetere?", error=type(e).__name__).to_dict(),
                                 "id": str(uuid.uuid4())}]}
        from .brain import CHAT_TRACE
        res = ExpertResult(name="alfred", label=label, message=clean_reply(text), trace=CHAT_TRACE.get())
        return {"results": [{**res.to_dict(), "id": str(uuid.uuid4())}]}

    async def finish(state: State) -> dict:
        # ordine stabile: come deciso dal router (i nodi paralleli possono finire in qualunque ordine)
        order = {a["expert"]: i for i, a in enumerate(state.get("assignments") or [])}
        results = sorted(state.get("results") or [], key=lambda r: order.get(r["name"], -1))
        ts = int(time.time() * 1000)   # per la cronologia dell'app
        new = []
        for r in results:
            if r.get("message"):
                # id e orario uguali a quelli del messaggio che arriva all'app (service._deliver): così la cronologia
                # ripresa all'apertura riconosce i messaggi già arrivati e non li duplica
                new.append(AIMessage(content=r["message"], name=r["name"], id=r.get("id") or str(uuid.uuid4()),
                                     additional_kwargs={"ts": ts}))
        msgs = list(state.get("messages") or [])
        overflow = len(msgs) + len(new) - history_kept
        removals = [RemoveMessage(id=m.id) for m in msgs[:overflow]] if overflow > 0 else []
        return {"messages": [*removals, *new]}

    g = StateGraph(State)
    g.add_node("route", route)
    g.add_node("expert", expert)
    g.add_node("alfred", alfred)
    g.add_node("finish", finish)
    g.add_edge(START, "route")
    g.add_conditional_edges("route", fan_out, ["expert", "alfred"])
    g.add_edge("expert", "finish")
    g.add_edge("alfred", "finish")
    g.add_edge("finish", END)
    return g.compile(checkpointer=checkpointer)
