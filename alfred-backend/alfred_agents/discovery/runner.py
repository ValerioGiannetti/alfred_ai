"""Missioni di scoperta in background: avvio, stato, stop, rapporto finale con i file, notifica."""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Awaitable, Callable

from langchain_core.tools import tool
from typing import Literal

from pydantic import BaseModel, Field

from ..tools import _turn
from . import sandbox
from .engine import DiscoveryStore, Evolution, problems_text, report_md, score_chart
from .problems import registry

log = logging.getLogger(__name__)


def make_llm(settings, local=None):
    """Il generatore: un modello Groq (DISCOVERY_MODEL, altrimenti il modello di Alfred) o un adattatore locale."""
    import os
    adapter = os.getenv("DISCOVERY_LOCAL_ADAPTER", "").strip()
    if adapter and local is not None:
        llm = local(adapter)
    else:
        from langchain_groq import ChatGroq
        from model_profiles import profile_for
        model = os.getenv("DISCOVERY_MODEL", "").strip() or settings.model
        prof = profile_for(model)
        kw = {}
        effort = os.getenv("DISCOVERY_REASONING_EFFORT", "").strip() or getattr(prof, "reasoning_effort", None)
        if effort:
            kw["reasoning_effort"] = effort
        fmt = getattr(prof, "reasoning_format", None)
        if fmt:
            kw["reasoning_format"] = fmt
        from ..usage import meter
        llm = ChatGroq(model=model, temperature=0.9, max_tokens=12000, max_retries=3, **kw, **meter("scoperta"))

    async def call(messages: list[dict]) -> str:
        from langchain_core.messages import HumanMessage, SystemMessage
        msgs = [SystemMessage(m["content"]) if m["role"] == "system" else HumanMessage(m["content"])
                for m in messages]
        r = await llm.ainvoke(msgs)
        return r.content if isinstance(r.content, str) else str(r.content)
    return call


class DiscoveryRunner:
    def __init__(self, store: DiscoveryStore, llm, files_root: str | None,
                 deliver: Callable[[str, dict, str], Awaitable[None]], projects=None, parallel: int = 2):
        self.store, self.llm, self.deliver = store, llm, deliver
        self.files_root = Path(files_root) if files_root else None
        self.projects = projects
        self.parallel = parallel
        self.tasks: dict[int, asyncio.Task] = {}
        self.cancels: dict[int, asyncio.Event] = {}

    async def start(self, uid: str, problem_id: str, params: dict | None, goal: str | None, iterations: int,
                    hours: float, project_id: int | None) -> tuple[int | None, str]:
        probs = registry()
        pb = probs.get(problem_id)
        if pb is None:
            return None, f"Problema sconosciuto. Disponibili:\n{problems_text()}"
        busy = await self.store.running(uid)
        if busy:
            return None, (f"C'è già una missione di scoperta in corso (id {busy['id']}, {busy['problem']}): "
                          "aspetta che finisca o fermala.")
        p = pb.clean_params(params)
        iterations = max(10, min(int(iterations), 3000))
        hours = max(0.1, min(float(hours), 24.0))
        rid = await self.store.create(uid, pb.id, p, goal, iterations, project_id)
        ev = asyncio.Event()
        self.cancels[rid] = ev
        self.tasks[rid] = asyncio.create_task(self._run(uid, rid, pb, p, goal, iterations, hours, ev))
        return rid, "ok"

    async def stop(self, uid: str, rid: int) -> bool:
        run = await self.store.get(uid, rid)
        if not run or rid not in self.cancels:
            return False
        self.cancels[rid].set()
        return True

    async def _run(self, uid, rid, pb, p, goal, iterations, hours, cancel) -> None:
        reference = None
        try:
            if pb.reference is not None:
                reference = await asyncio.to_thread(pb.reference, p)
                await self.store.update(rid, reference=json.dumps(reference, ensure_ascii=False))
            target = None
            if pb.id == "rete" and reference and reference.get("ottimo_noto"):
                target = 100 - reference["ottimo_noto"] - 0.1 * 99    # al pari dell'ottimo noto
            evo = Evolution(pb, p, self.llm, self.store, rid, iterations=iterations, parallel=self.parallel,
                            max_hours=hours, goal=goal, target=target)
            reason = await evo.run(cancel)
            status = "done"
        except Exception as e:  # noqa: BLE001
            log.exception("Scoperta %s fallita", rid)
            reason, status = f"errore: {type(e).__name__}: {e}"[:300], "failed"
        finally:
            self.tasks.pop(rid, None)
            self.cancels.pop(rid, None)
        run = await self.store.get(uid, rid) or {}
        best = await self.store.program(run["best_id"]) if run.get("best_id") else None
        files: dict[str, bytes] = {}
        if best:
            files["migliore.py"] = best["code"].encode()
            hist = await self.store.history(rid)
            ref_score = (reference or {}).get("punteggio")
            files["progressi.png"] = score_chart(hist, ref_score, pb.title)
            if best["valid"] and pb.artifacts is not None:
                res = await asyncio.to_thread(sandbox.run, best["code"], pb.entry, pb.timeout)
                if res.get("ok"):
                    try:
                        files.update(await asyncio.to_thread(pb.artifacts, res["result"], p))
                    except Exception:  # noqa: BLE001
                        log.exception("Scoperta %s: file del problema non generati", rid)
        report = report_md(run, pb, p, best, reason, reference, sorted(files))
        folder = await asyncio.to_thread(self._write, uid, rid, pb.id, report, files)
        await self.store.update(rid, status=status, report=report, folder=folder, finished=_ms(),
                                error=None if status == "done" else reason)
        if run.get("project_id") and self.projects is not None:
            try:
                await self.projects.save_note(uid, int(run["project_id"]), "nota", f"Scoperta: {pb.title}", report,
                                              "markdown", None, f"scoperte/{rid}-{pb.id}.md")
            except Exception:  # noqa: BLE001
                log.exception("Scoperta %s: nota nel progetto non salvata", rid)
        run = await self.store.get(uid, rid) or run
        summary = self.summary(run, pb, best, reference, reason)
        try:
            await self.deliver(uid, run, summary)
        except Exception:  # noqa: BLE001
            log.exception("Scoperta %s: consegna fallita", rid)

    def _write(self, uid, rid, pid, report, files) -> str | None:
        if self.files_root is None:
            return None
        from ..project_files import ProjectFiles
        folder = ProjectFiles(self.files_root).user_dir(uid) / "scoperte" / f"{rid}-{pid}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "rapporto.md").write_text(report, encoding="utf-8")
        for name, data in files.items():
            (folder / name).write_bytes(data)
        return f"progetti/{folder.relative_to(self.files_root)}"

    @staticmethod
    def summary(run: dict, pb, best: dict | None, reference: dict | None, reason: str) -> str:
        if not best:
            return f"La missione di scoperta «{pb.title}» si è fermata senza risultati ({reason})."
        lines = [f"Missione di scoperta «{pb.title}» conclusa ({reason}, {run.get('done', 0)} iterazioni).",
                 f"Migliore: punteggio {best['score']:.6g} ({'valido' if best['valid'] else 'non valido'}) — "
                 f"{best['feedback']}"]
        if run.get("initial_score") is not None:
            lines.append(f"Partenza: {run['initial_score']:.6g}.")
        if reference:
            ref = ", ".join(f"{k} {v}" for k, v in reference.items() if v is not None and not isinstance(v, dict))
            lines.append(f"Riferimento: {ref[:300]}.")
        if run.get("folder"):
            lines.append(f"Rapporto, programma e file in {run['folder']}/.")
        return "\n".join(lines)


def _ms() -> int:
    import time
    return int(time.time() * 1000)


# --------------------------------------------------------------------------- tool
_runner: DiscoveryRunner | None = None


def configure(runner: DiscoveryRunner | None) -> None:
    global _runner
    _runner = runner


@tool
async def discovery_problems() -> str:
    """I problemi che il laboratorio di scoperta sa attaccare (ognuno con un verificatore affidabile) e i loro
    parametri."""
    return problems_text()


class StartInput(BaseModel):
    problem: Literal["staffa", "filtro", "rete", "cerchi"]
    params: dict = Field(default_factory=dict, description="parametri da cambiare (vedi la guida)")
    goal: str | None = None
    iterations: int = 200
    hours: float = 4.0
    project_id: int | None = None


@tool(args_schema=StartInput)
async def discovery_start(problem: str, params: dict | None = None, goal: str | None = None, iterations: int = 200,
                          hours: float = 4.0, project_id: int | None = None) -> str:
    """Avvia in background una missione di scoperta (evoluzione di soluzioni con verificatore); alla fine arriva
    il rapporto. Prima leggi read_reference('scoperta.md')."""
    if _runner is None:
        return "Laboratorio di scoperta non disponibile su questo server."
    rid, msg = await _runner.start(_turn().user_id, problem.strip().lower(), params or {}, goal, iterations, hours,
                                   project_id)
    if rid is None:
        return msg
    return (f"Missione di scoperta avviata (id {rid}, problema {problem}, fino a {iterations} tentativi o {hours:g} "
            "ore). Dillo all'utente in una frase: lo avviserai con il rapporto quando finisce.")


@tool
async def discovery_status(run_id: int | None = None) -> str:
    """Stato delle missioni di scoperta (in corso o finite), oppure di una missione precisa."""
    if _runner is None:
        return "Laboratorio di scoperta non disponibile su questo server."
    uid = _turn().user_id
    runs = [await _runner.store.get(uid, run_id)] if run_id else await _runner.store.runs(uid, 8)
    runs = [r for r in runs if r]
    if not runs:
        return "Nessuna missione di scoperta."
    out = []
    for r in runs:
        best = f"{r['best_score']:.6g}" if r.get("best_score") is not None else "-"
        out.append(f"id={r['id']} · {r['problem']} · {r['status']} · {r['done']}/{r['iterations']} tentativi · "
                   f"migliore {best} (partenza {r.get('initial_score')})"
                   + (f" · file in {r['folder']}" if r.get("folder") else ""))
        if run_id and r.get("report"):
            out.append(r["report"][:3500])
    return "\n".join(out)


@tool
async def discovery_stop(run_id: int) -> str:
    """Ferma una missione di scoperta in corso: il rapporto arriva comunque con il migliore trovato fin lì."""
    if _runner is None:
        return "Laboratorio di scoperta non disponibile su questo server."
    ok = await _runner.stop(_turn().user_id, run_id)
    return "Missione in chiusura: arriva il rapporto con il migliore trovato." if ok else "Missione non in corso."


DISCOVERY_TOOLS = [discovery_start, discovery_status, discovery_stop]     # l'elenco dei problemi è nella guida
