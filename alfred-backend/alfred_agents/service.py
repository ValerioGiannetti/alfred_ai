"""Sessione WebSocket: traduce i messaggi dell'app in azioni e applica i risultati del grafo.

- Ogni messaggio pesante (chat, foto, concierge) gira in un task: la connessione continua a rispondere.
- Un lock per utente serializza i turni di chat (due telefoni dello stesso utente non si pestano i piedi).
- Ciò che non si riesce a consegnare (app disconnessa) resta in coda e parte alla riconnessione.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import defaultdict, deque
import uuid
from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from langchain_core.messages import HumanMessage

from alfred_food.ws import handle_food_analyze
from alfred_training.ws import handle_workout_session

from . import protocol as P
from .graph import RESET
from .plans import ExpertOut, PlanOut, apply_update, effective_start, new_plan_id, plan_digest, to_app_plan
from .store import profile_text
from .tools import Turn, current_turn

log = logging.getLogger("alfred.session")

WEEKDAYS_IT = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
MONTHS_IT = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre",
             "ottobre", "novembre", "dicembre"]
PENDING_MAX = 50


class Connection:
    def __init__(self, send_text: Callable[[str], Awaitable[None]], user, device: str = ""):
        self._send_text = send_text
        self.user = user
        self.device = device
        self._lock = asyncio.Lock()
        self.open = True

    async def send(self, env: dict) -> bool:
        if not self.open:
            return False
        try:
            async with self._lock:  # un frame alla volta anche da task diversi
                await self._send_text(json.dumps(env, ensure_ascii=False))
            return True
        except Exception:
            self.open = False
            return False


class Hub:
    """Connessioni aperte per utente + coda di ciò che non è stato consegnato."""

    def __init__(self):
        self.conns: dict[str, set[Connection]] = defaultdict(set)
        self.pending: dict[str, deque] = defaultdict(lambda: deque(maxlen=PENDING_MAX))

    async def add(self, conn: Connection) -> None:
        self.conns[conn.user.id].add(conn)
        queue = self.pending.pop(conn.user.id, None)
        while queue:
            env = queue.popleft()
            if not await conn.send(env):
                self.pending[conn.user.id].appendleft(env)
                break

    def remove(self, conn: Connection) -> None:
        conn.open = False
        self.conns[conn.user.id].discard(conn)

    async def reply(self, conn: Connection, env: dict, durable: bool = True) -> None:
        """Alla connessione che ha chiesto; se è caduta, a un'altra dello stesso utente o in coda."""
        if await conn.send(env):
            return
        for other in list(self.conns.get(conn.user.id, ())):
            if other is not conn and await other.send(env):
                return
        if durable:
            self.pending[conn.user.id].append(env)

    async def broadcast_family(self, family_id: str, env: dict) -> None:
        """A tutti i telefoni collegati della famiglia (lista della spesa condivisa). Niente coda."""
        for conns in list(self.conns.values()):
            for c in list(conns):
                if c.user.family_id == family_id:
                    await c.send(env)

    async def broadcast(self, user_id: str, env: dict) -> None:
        delivered = False
        for c in list(self.conns.get(user_id, ())):
            delivered |= await c.send(env)
        if not delivered:
            self.pending[user_id].append(env)


def _mem_line(m: dict) -> str:
    ts = m.get("ts")
    when = datetime.fromtimestamp(ts / 1000).strftime("%d/%m/%Y") if ts else "data sconosciuta"
    return f"(salvato il {when}) {m['text']}"


def _history_args(p: dict) -> dict:
    out = {}
    for k in ("since", "before", "limit"):
        try:
            if p.get(k) is not None:
                out[k] = int(p[k])
        except (TypeError, ValueError):
            pass
    if "limit" in out:
        out["limit"] = max(1, min(out["limit"], 60))
    return out


ACTIVITY_LEVELS = ("sedentario", "leggero", "moderato", "intenso", "molto_intenso")


def kcal_need(p: dict) -> dict:
    """Fabbisogno giornaliero per l'app, con la stessa formula del nutrizionista (compute_macros).
    Niente numeri per i minorenni (servono valutazioni pediatriche) o senza peso."""
    from .tools import compute_macros
    missing = [label for key, label in (("weight_kg", "peso"), ("height_cm", "altezza"), ("age", "età"),
                                        ("sex", "sesso"), ("activity_level", "attività")) if not p.get(key)]
    if not p.get("weight_kg") or (p.get("age") and int(p["age"]) < 18):
        return {"need": None, "needMissing": missing}
    r = compute_macros(float(p["weight_kg"]), p.get("height_cm"), p.get("age"), p.get("sex"),
                       p.get("activity_level"), p.get("goal"))
    return {"need": {"bmr": r["bmr"], "tdee": r["tdee"], "goal": r["goal"], "targetKcal": r["target_kcal"],
                     "proteinG": r["protein_g"], "carbsG": r["carbs_g"], "fatG": r["fat_g"], "method": r["method"],
                     "notes": r["notes"]}, "needMissing": missing}


def _traces_on(svc) -> bool:
    """Tracce attive: solo allora le risposte si possono valutare con 👍/👎."""
    t = getattr(svc, "traces", None)
    return t is not None and getattr(t, "enabled", True)


class AlfredService:
    def __init__(self, settings, store, memory, registry, brain, graph, concierge=None, food_analyzer=None,
                 *, google=None, actions=None, briefing=None, fcm=None, household=None, trips=None, products=None,
                 study=None, documents=None, cookbook=None, projects=None, health=None, traces=None):
        self.s = settings
        self.store = store
        self.memory = memory
        self.registry = registry
        self.brain = brain
        self.graph = graph
        self.concierge = concierge
        self.food = food_analyzer
        self.google = google
        self.actions = actions
        self.briefing = briefing
        # quadro della giornata per tutti gli esperti (dati in codice, cache di qualche minuto)
        from .overview import DayOverview
        self.overview = (DayOverview(briefing, health=health, projects=projects)
                         if briefing is not None else None)
        self.projects = projects     # Officina: progetti personali
        self.health = health         # riepiloghi da Health Connect (solo se l'utente li condivide)
        self.traces = traces         # tracce e giudizi per addestrare gli esperti (traces.py)
        self.researches = None       # ricerche approfondite (research.py), collegate all'avvio
        self.files_root = None       # cartella dei file sul server (PROJECTS_DIR)
        self.fcm = fcm
        self.household = household
        self.trips = trips
        self.products = products
        self.study = study
        self.documents = documents   # documenti personali: mai nel contesto dei modelli
        self.cookbook = cookbook     # ricettario di famiglia
        self.reports = None          # MonthlyReports, collegato all'avvio
        from .tools import set_meal_logger, set_plan_deleter
        set_plan_deleter(self.delete_plan)
        if food_analyzer is not None:
            set_meal_logger(self.log_meal_from_chat)
        self.hub = Hub()
        self.proactive = None   # ProactiveEngine, collegato all'avvio
        if self.study is not None:   # dopo la conferma di "elimina percorso" la schermata Studio si aggiorna
            from . import study as study_mod
            study_mod.configure(self.study, on_deleted=self._study_refresh)
        if self.projects is not None:
            from . import projects as projects_mod
            projects_mod.configure(self.projects, on_deleted=self.projects_refresh)
        self.user_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.tasks: set[asyncio.Task] = set()
        # id dei messaggi già elaborati: l'app ritrasmette la sua coda dopo una riconnessione
        self.seen: dict[str, deque] = defaultdict(lambda: deque(maxlen=200))

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    # ------------------------------------------------------------------ dispatch
    async def handle_raw(self, conn: Connection, raw: str) -> None:
        try:
            env = json.loads(raw)
            if not isinstance(env, dict) or not isinstance(env.get("type"), str):
                raise ValueError
        except ValueError:
            await conn.send(P.error("Messaggio non valido", "bad_request"))
            return
        t = env["type"]
        env.setdefault("payload", {})
        if not isinstance(env["payload"], dict):
            env["payload"] = {}
        if self.s.log_content:
            log.debug("[IN] %s %s %s", conn.user.id, t, raw[:500])
        else:
            log.info("[IN] user=%s type=%s id=%s", conn.user.id, t, env.get("id"))

        if t == P.PING:
            await conn.send(P.envelope(P.PONG))
        elif t == P.PONG:
            pass
        elif t == P.CHAT_MESSAGE:
            self._spawn(self.on_chat(conn, env))
        elif t == P.PLAN_REQUEST:
            self._spawn(self.on_plan_request(conn, env))
        elif t == P.PLAN_CONFIRM:
            await self.on_plan_confirm(conn, env)
        elif t == P.PLAN_PROGRESS:
            p = env["payload"]
            await self.store.log_event(conn.user.id, "plan.progress", p, p.get("domain"), p.get("ts"))
        elif t in (P.REPORTS_REQUEST, P.REPORT_GENERATE):
            await self.on_reports(conn, env)
        elif t in (P.RECIPES_REQUEST, P.RECIPES_UPDATE):
            await self.on_recipes(conn, env)
        elif t == P.CHAT_HISTORY_REQUEST:
            await self.on_chat_history(conn, **_history_args(env["payload"]))
        elif t == P.CHAT_CLEAR:
            await self.on_chat_clear(conn)
        elif t in (P.BODY_REQUEST, P.BODY_UPDATE):
            await self.on_body(conn, env)
        elif t == P.MEAL_LOG:
            p = env["payload"]
            await self.store.log_event(conn.user.id, "meal.log", p, "nutrition", p.get("ts"))
        elif t == P.WORKOUT_SESSION:
            self._spawn(self.on_workout(conn, env))
        elif t == P.FOOD_ANALYZE:
            self._spawn(self.on_food(conn, env))
        elif t.startswith(P.CONCIERGE_PREFIX):
            self._spawn(self.on_concierge(conn, env))
        elif t in (P.ACTION_CONFIRM, P.ACTION_CANCEL):
            self._spawn(self.on_action(conn, env))
        elif t in (P.GOOGLE_CONNECT, P.GOOGLE_DISCONNECT, P.GOOGLE_STATUS_REQUEST):
            self._spawn(self.on_google(conn, env))
        elif t in (P.SHOPPING_REQUEST, P.SHOPPING_UPDATE):
            await self.on_shopping(conn, env)
        elif t in (P.STUDY_REQUEST, P.STUDY_UPDATE):
            await self.on_study(conn, env)
        elif t in (P.PROJECTS_REQUEST, P.PROJECTS_UPDATE):
            await self.on_projects(conn, env)
        elif t == P.HEALTH_SYNC:
            await self.on_health(conn, env)
        elif t == P.CHAT_FEEDBACK:
            await self.on_feedback(conn, env)
        elif t in (P.RESEARCH_REQUEST, P.RESEARCH_GET, P.RESEARCH_UPDATE):
            await self.on_research(conn, env)
        elif t == P.PLAN_DELETE:   # dal pulsante "Elimina programma" (l'app ha già chiesto conferma)
            domain = env["payload"].get("domain")
            if domain in ("nutrition", "training"):
                await self.delete_plan(conn.user.id, domain)
        elif t in (P.PANTRY_REQUEST, P.PANTRY_UPDATE, P.PRODUCT_LOOKUP):
            await self.on_pantry(conn, env)
        elif t in (P.DOCUMENTS_REQUEST, P.DOCUMENTS_UPDATE):
            await self.on_documents(conn, env)
        elif t in (P.TRIP_REQUEST, P.TRIP_UPDATE):
            await self.on_trip(conn, env)
        elif t == P.DEVICE_LOCATION:
            await self.on_location(conn, env)
        elif t == P.EXERCISE_REQUEST:
            await self.on_exercise(conn, env)
        elif t == P.RECIPE_REQUEST:
            self._spawn(self.on_recipe(conn, env))
        elif t == P.BRIEFING_CONFIG:
            await self.on_briefing_config(conn, env)
        elif t == P.PROACTIVE_FEEDBACK:
            p = env["payload"]
            if self.proactive is not None and p.get("id"):
                await self.proactive.feedback(conn.user.id, str(p["id"]), bool(p.get("accepted")))
        elif t == P.DEVICE_REGISTER:
            p = env["payload"]
            if p.get("fcmToken"):
                await self.store.register_device(conn.user.id, p["fcmToken"], p.get("platform"), p.get("timezone"),
                                                 p.get("appVersion"))
                log.info("Telefono registrato per le push: %s (app %s)", conn.user.id, p.get("appVersion"))
                # conferma all'app: in Impostazioni mostra "registrato sul server"
                await conn.send(P.envelope(P.DEVICE_REGISTERED, {"push": self.fcm is not None}))
        else:
            log.warning("Tipo non gestito: %s", t)
            await conn.send(P.error(f"Tipo di messaggio non supportato: {t}", "unsupported"))

    # ------------------------------------------------------------------ chat
    async def on_chat(self, conn: Connection, env: dict, *, ack: bool = True) -> None:
        p = env["payload"]
        text = str(p.get("text") or "").strip()
        msg_id = env.get("id")
        if ack and msg_id:
            await conn.send(P.envelope(P.CHAT_ACK, {"id": msg_id}))
        if not text:
            return
        user = conn.user
        if msg_id:
            if msg_id in self.seen[user.id]:
                log.info("Messaggio %s già elaborato: solo conferma", msg_id)
                return
            self.seen[user.id].append(msg_id)
        async with self.user_locks[user.id]:
            await conn.send(P.envelope(P.CHAT_TYPING, {"typing": True, "agent": self.registry.orchestrator.label}))
            try:
                if self.traces is not None:   # "no, intendevo…": la risposta di prima non andava
                    await self.traces.mark_correction(conn.user.id, text)
                results, turn = await self._run_turn(conn, text, msg_id, voice=p.get("source") == "voice")
                # prima le tracce, poi le risposte: un 👍 dato subito deve trovare la traccia già salvata
                await self._save_traces(conn.user.id, text, results)
                await self._deliver(conn, results, turn, msg_id)
            except Exception:
                log.exception("Turno fallito per %s", user.id)
                await self.hub.reply(conn, P.envelope(P.CHAT_REPLY, {
                    "text": "Scusami, qualcosa non ha funzionato. Riprova tra poco.",
                    "agent": self.registry.orchestrator.label, "replyTo": msg_id}))
                return
            finally:
                await conn.send(P.envelope(P.CHAT_TYPING, {"typing": False}))
        if self.s.memory_learning and len(text) >= 12:
            reply = "\n".join(r["message"] for r in results if r.get("message"))
            self._spawn(self._learn(user.id, text, reply))

    async def _run_turn(self, conn: Connection, text: str, msg_id: str | None, voice: bool):
        user = conn.user
        profile = await self.store.profile(user.id)
        ctx, domain_ctx = await self._context(user.id, profile, text, voice)
        turn = Turn(user_id=user.id, profile=profile, default_city=self.s.default_city,
                    tz=await self.store.timezone(user.id, self.s.timezone),
                    location=(await self.store.settings(user.id)).get("location"), household=user.family_id,
                    user_text=text)
        token = current_turn.set(turn)
        results: list[dict] = []
        try:
            now_ms = int(time.time() * 1000)
            human = HumanMessage(content=text, id=msg_id, additional_kwargs={"ts": now_ms}) if msg_id else \
                HumanMessage(content=text, additional_kwargs={"ts": now_ms})
            inputs = {"messages": [human],
                      "ctx": ctx, "domain_ctx": domain_ctx, "assignments": [], "results": RESET}
            config = {"configurable": {"thread_id": user.id}, "recursion_limit": 12}
            async for update in self.graph.astream(inputs, config=config, stream_mode="updates"):
                for node, out in update.items():
                    if node == "route" and out and out.get("assignments"):
                        for a in out["assignments"]:  # "Nutrizionista sta scrivendo…"
                            await conn.send(P.envelope(P.CHAT_TYPING, {"typing": True,
                                                                         "agent": self.registry.label(a["expert"])}))
                    elif node in ("expert", "alfred") and out:
                        results.extend(out.get("results") or [])
        finally:
            current_turn.reset(token)
        return results, turn

    async def _context(self, user_id: str, profile: dict, text: str, voice: bool) -> tuple[str, dict[str, str]]:
        tz = await self.store.timezone(user_id, self.s.timezone)
        now = datetime.now(ZoneInfo(tz))
        parts = [f"## Oggi\n{WEEKDAYS_IT[now.weekday()]} {now.day} {MONTHS_IT[now.month - 1]} {now.year}, "
                 f"ore {now:%H:%M} ({tz})."]
        if voice:
            parts.append("Messaggio VOCALE: rispondi breve (max 3 frasi), adatto a essere letto ad alta voce, "
                         "senza elenchi né simboli. Breve vale SOLO per la risposta parlata: il lavoro lo fai per "
                         "intero come per un messaggio scritto (salvare codice e file dei progetti, creare eventi, "
                         "aggiornare liste e piani con i tool). Non leggere codice né percorsi di file: di' cosa hai "
                         "salvato e dove in parole semplici (es. \"il firmware è nella cartella del progetto\").")
        parts.append("## Profilo dell'utente\n" + profile_text(profile))
        loc = (await self.store.settings(user_id)).get("location")
        if loc and loc.get("city"):
            age_min = max(0, int((now.timestamp() * 1000 - int(loc.get("ts") or 0)) / 60000))
            when = f"{age_min} min fa" if age_min < 120 else f"{age_min // 60} ore fa"
            parts.append(f"## Posizione attuale (dal telefono, {when})\n{loc['city']}"
                         + (" — potrebbe non essere più aggiornata" if age_min > 360 else ""))
        habits = await self.store.habits_summary(user_id, tz=tz)
        if habits:
            parts.append("## Abitudini (dati reali dell'app: programma ultime 4 settimane, pasti e coach ultimi 14 giorni)\n"
                         + habits)
        try:
            mems = await self.memory.recall(user_id, text, None, k=self.s.memory_top_k)
        except Exception:
            log.exception("Qdrant: recall fallito")
            mems = []
        if mems:
            # con la data in cui è stato salvato: un ricordo non è una notizia di oggi (un "ha un colloquio" salvato
            # giorni fa era finito nel briefing come impegno di oggi)
            parts.append("## Ricordi pertinenti (salvati in passato, con la data: NON sono fatti di oggi, e gli "
                         "impegni si prendono solo dall'agenda)\n" + "\n".join(f"- {_mem_line(m)}" for m in mems))
        status_lines, domain_ctx = [], {}
        for domain in ("nutrition", "training"):
            label = P.DOMAIN_LABEL[domain]
            active = await self.store.current_plan(user_id, domain, "active")
            proposed = await self.store.current_plan(user_id, domain, "proposed")
            plan = active or proposed
            if plan:
                st = "attivo" if active else "proposto, in attesa di conferma"
                start = (plan.get("app") or {}).get("startDate")
                today_iso = datetime.now(ZoneInfo(await self.store.timezone(user_id, self.s.timezone))).date().isoformat()
                if start and start > today_iso:
                    st += f", inizia il {start}: fino ad allora NON è in corso"
                status_lines.append(f"- {label}: \"{plan['source'].get('title')}\" ({st})")
                domain_ctx[domain] = (f"## Programma attuale ({st})\nPer modifiche usa plan_action='update': "
                                      "modifiche puntuali delle singole voci (item_ops), giorni interi solo se "
                                      "cambia tutta la giornata.\n" + plan_digest(PlanOut(**plan["source"])))
            else:
                status_lines.append(f"- {label}: nessun programma")
        parts.append("## Programmi\n" + "\n".join(status_lines))
        if self.overview is not None:
            try:
                from .overview import overview_text
                ov = overview_text(await self.overview.get(user_id, tz, now))
            except Exception:  # noqa: BLE001 — il quadro è un di più: senza, la risposta parte lo stesso
                log.exception("Quadro della giornata non disponibile")
                ov = ""
            if ov:
                parts.append("## Quadro della giornata (dati veri dell'app: usalo per collegare le cose quando "
                             "cambia la risposta, non elencarlo; gli impegni sono solo quelli in agenda)\n" + ov)
        if self.google is not None and self.google.enabled:
            st = await self.google.auth.status(user_id)
            parts.append("## Account Google\n" + (f"Collegato ({st.get('email')}): calendario e posta disponibili"
                                                    if st.get("connected") else
                                                    "Non collegato: per agenda e posta va collegato da "
                                                    "Impostazioni → Account Google"))
        return "\n\n".join(parts), domain_ctx

    async def _save_traces(self, user_id: str, text: str, results: list[dict]) -> None:
        if self.traces is None:
            return
        for r in results:
            if r.get("trace") and r.get("id") and r.get("message"):
                try:
                    await self.traces.add(r["id"], user_id, r["name"], text, r["message"], r["trace"], r.get("error"))
                except Exception:  # noqa: BLE001 — una traccia persa non deve fermare la conversazione
                    log.exception("Traccia non salvata")

    async def on_feedback(self, conn: Connection, env: dict) -> None:
        """👍/👎 su una risposta (id = id del messaggio), con un commento facoltativo. Risponde sempre con
        l'esito, così l'app non mostra un giudizio che il server non ha salvato."""
        p = env.get("payload") or {}
        try:
            mid, rating = str(p["id"]), max(-1, min(1, int(p.get("rating", 0))))
        except (KeyError, TypeError, ValueError):
            await conn.send(P.error("Dati non validi", "bad_request", "feedback"))
            return
        ok = False
        if _traces_on(self):
            ok = await self.traces.rate(conn.user.id, mid, rating, p.get("comment"))
        if not ok:
            log.info("Giudizio su una risposta senza traccia (%s)", mid)
        # a tutti i telefoni dell'utente: il giudizio si vede uguale ovunque
        await self.hub.broadcast(conn.user.id, P.envelope(P.CHAT_FEEDBACK_RESULT,
                                                          {"id": mid, "rating": rating, "ok": ok}))

    async def _deliver(self, conn: Connection, results: list[dict], turn: Turn, msg_id: str | None) -> None:
        plan_envs = []
        for r in results:
            if r.get("out") and r.get("plan_action") in ("create", "update") and r.get("domain"):
                env = await self._apply_plan(conn.user.id, r["domain"], ExpertOut(**r["out"]))
                if env:
                    plan_envs.append(env)
            if r.get("message"):
                await self.hub.reply(conn, P.envelope(P.CHAT_REPLY, {
                    "text": r["message"], "agent": r["label"], "replyTo": msg_id,
                    "rateable": _traces_on(self) and bool(r.get("trace"))}, r.get("id")))
        if turn.cards:
            await self.hub.reply(conn, P.envelope(P.CONCIERGE_CARDS, {"cards": turn.cards, "city": turn.card_city}))
        for r in turn.recipe_cards:   # dopo il testo: il messaggio del cuoco introduce la card
            await self.hub.reply(conn, P.envelope(P.RECIPE_CARD, r))
        if turn.recipe_cards and self.cookbook is not None:   # nuove "recenti" per tutta la famiglia
            await self.hub.broadcast_family(conn.user.family_id, await self._recipes_env(conn.user.family_id))
        if self.overview is not None and (turn.shopping_changed or turn.pantry_changed or turn.trips_changed
                                          or turn.study_changed or turn.projects_changed or turn.proposals
                                          or plan_envs):
            self.overview.invalidate(conn.user.id)
        if turn.shopping_changed and self.household is not None:
            await self.hub.broadcast_family(conn.user.family_id, await self._shopping_env(conn.user.family_id))
        if turn.study_changed and self.study is not None:
            await self.hub.broadcast(conn.user.id, await self._study_env(conn))
        if turn.projects_changed and self.projects is not None:
            await self.hub.broadcast(conn.user.id, await self._projects_env(conn.user.id))
        if turn.pantry_changed and self.household is not None:
            await self.hub.broadcast_family(conn.user.family_id, await self._pantry_env(conn.user.family_id))
        if turn.trips_changed and self.trips is not None:
            await self.hub.broadcast_family(conn.user.family_id, await self._trips_env(conn))
        for env in turn.proposals:  # proposte di prenotazione: l'utente conferma con un tocco
            await self.hub.reply(conn, env, durable=False)
        for env in plan_envs:  # i piani vanno a tutti i telefoni dell'utente
            await self.hub.broadcast(conn.user.id, env)

    async def _apply_plan(self, user_id: str, domain: str, out: ExpertOut) -> dict | None:
        profile = await self.store.profile(user_id)
        weight = profile.get("weight_kg")
        if out.plan_action == "update":
            base = (await self.store.current_plan(user_id, domain, "active")
                    or await self.store.current_plan(user_id, domain, "proposed"))
            if base is not None:
                plan = apply_update(PlanOut(**base["source"]), out)
                # stesso id: se il programma è attivo l'app aggiorna i contenuti senza chiedere conferma
                app = to_app_plan(plan, domain, base["id"], base["status"], weight)
                await self.store.save_plan(user_id, domain, base["id"], base["status"], plan.model_dump(), app)
                return P.envelope(P.PLAN_DATA, app)
            if out.plan is None:
                log.warning("Update senza programma esistente per %s/%s", user_id, domain)
                return None
        if out.plan is None:
            return None
        plan_id = new_plan_id(domain)
        now = datetime.now(ZoneInfo(await self.store.timezone(user_id, self.s.timezone)))
        out.plan.start_date = effective_start(out.plan, now).isoformat()
        app = to_app_plan(out.plan, domain, plan_id, "proposed", weight)
        await self.store.save_plan(user_id, domain, plan_id, "proposed", out.plan.model_dump(), app)
        return P.envelope(P.PLAN_DATA, app)

    async def _learn(self, user_id: str, text: str, reply: str) -> None:
        try:
            profile = await self.store.profile(user_id)
            tz = await self.store.timezone(user_id, self.s.timezone)
            learned = await self.brain.learn(text, reply, profile_text(profile),
                                             today=datetime.now(ZoneInfo(tz)).strftime("%d/%m/%Y"))
            patch = learned.profile.model_dump(exclude_none=True)
            patch = {k: v for k, v in patch.items() if v not in ([], "")}
            if patch:
                await self.store.update_profile(user_id, patch)
                log.info("Profilo %s aggiornato: %s", user_id, list(patch))
                if "weight_kg" in patch:   # peso detto in chat: entra nello storico come quello inserito nell'app
                    await self.store.log_event(user_id, "body.weight", {"weightKg": patch["weight_kg"]}, "nutrition")
                if {"weight_kg", "height_cm"} & set(patch):
                    await self.hub.broadcast(user_id, await self._body_env(user_id))
            for m in learned.memories[:3]:
                await self.memory.remember(user_id, m.text, m.domain, m.kind)
            for q in learned.forget[:3]:
                n = await self.memory.forget(user_id, q)
                log.info("Dimenticati %s ricordi per '%s'", n, q[:40])
                for f in ("allergies", "dislikes", "injuries"):
                    await self.store.remove_profile_values(user_id, f, [q])
        except Exception:
            log.exception("Apprendimento fallito (il turno è comunque andato a buon fine)")

    # ------------------------------------------------------------------ piani
    async def on_plan_request(self, conn: Connection, env: dict) -> None:
        p = env["payload"]
        domain = p.get("domain")
        if domain not in ("nutrition", "training"):
            await conn.send(P.error("Dominio non valido", "bad_request"))
            return
        uid = conn.user.id
        if not p.get("regenerate"):
            plan = (await self.store.current_plan(uid, domain, "active")
                    or await self.store.current_plan(uid, domain, "proposed"))
            if plan:
                await conn.send(P.envelope(P.PLAN_DATA, plan["app"]))
            else:  # niente programma: lo dico all'app (altrimenti resta in caricamento), senza generarne uno
                await conn.send(P.envelope(P.PLAN_EMPTY, {"domain": domain}))
            return
        text = f"Preparami un nuovo programma settimanale di {P.DOMAIN_LABEL[domain].lower()}."
        await self.on_chat(conn, P.envelope(P.CHAT_MESSAGE, {"text": text}), ack=False)

    async def on_plan_confirm(self, conn: Connection, env: dict) -> None:
        p = env["payload"]
        uid, plan_id, domain = conn.user.id, p.get("planId", ""), p.get("domain")
        accepted = p.get("accepted") is True
        if self.overview is not None:
            self.overview.invalidate(uid)
        plan = await self.store.set_plan_status(uid, plan_id, "active" if accepted else "rejected")
        if plan is None:
            await conn.send(P.error("Programma non trovato", "not_found", domain))
            return
        if accepted:
            # confermato più tardi del previsto (es. la sera dopo): la partenza si sposta in avanti se serve
            source = PlanOut(**plan["source"])
            now = datetime.now(ZoneInfo(await self.store.timezone(uid, self.s.timezone)))
            start = effective_start(source, now).isoformat()
            if start != source.start_date:
                source.start_date = start
                plan["app"]["startDate"] = start
                plan["source"] = source.model_dump()
                await self.store.save_plan(uid, plan["domain"], plan_id, "active", plan["source"], plan["app"])
                await self.hub.broadcast(uid, P.envelope(P.PLAN_DATA, plan["app"]))
        await self.store.log_event(uid, "plan.confirmed" if accepted else "plan.rejected",
                                   {"planId": plan_id, "reminders": p.get("reminders", []),
                                    "localReminders": p.get("localReminders", True),
                                    "leadMinutes": p.get("leadMinutes", 0), "timezone": p.get("timezone")}, domain)
        if accepted:
            # gli altri telefoni dell'utente ricevono il programma già attivo (niente seconda conferma)
            for other in list(self.hub.conns.get(uid, ())):
                if other is not conn:
                    await other.send(P.envelope(P.PLAN_DATA, plan["app"]))
            if domain == "nutrition":
                await self._plan_shopping(conn, plan["app"])
        else:
            await self.hub.reply(conn, P.envelope(P.CHAT_REPLY, {
                "text": "Va bene, ho messo da parte la proposta. Dimmi cosa non ti convince e ne preparo un'altra.",
                "agent": P.DOMAIN_LABEL.get(domain, "Alfred")}))

    async def _plan_shopping(self, conn: Connection, plan_app: dict) -> None:
        """Piano alimentare confermato: la spesa dei primi 7 giorni va in lista (meno la dispensa). Le voci ancora
        da prendere di un piano precedente vengono sostituite."""
        if self.household is None:
            return
        fam = conn.user.family_id
        try:
            start = date.fromisoformat(plan_app.get("startDate") or "")
        except ValueError:
            start = await self._today(conn)
        try:
            res = await self.household.shopping_from_plan(fam, plan_app, start, 7, by=conn.user.id, replace_plan=True)
        except Exception:
            log.exception("Spesa dal piano non calcolata")
            return
        await self.hub.broadcast_family(fam, await self._shopping_env(fam))
        n = len(res["items"])
        text = (f"Ho messo nella lista della spesa {n} ingredienti per i primi 7 giorni del piano, togliendo quello "
                "che hai già in dispensa. La trovi in Spesa." if n else
                "Per i primi 7 giorni del piano hai già tutto in dispensa: niente da comprare.")
        await self.hub.reply(conn, P.envelope(P.CHAT_REPLY, {"text": text, "agent": "Spesa"}))

    # ------------------------------------------------------------------ lista della spesa (condivisa in famiglia)
    async def _shopping_env(self, family_id: str) -> dict:
        return P.envelope(P.SHOPPING_DATA, {"items": await self.household.shopping(family_id)})

    async def on_shopping(self, conn: Connection, env: dict) -> None:
        if self.household is None:
            await conn.send(P.error("Lista della spesa non disponibile", "unavailable", "shopping"))
            return
        fam, p = conn.user.family_id, env["payload"]
        if env["type"] == P.SHOPPING_REQUEST:
            await conn.send(await self._shopping_env(fam))
            return
        op = p.get("op")
        try:
            if op == "add" and p.get("name"):
                await self.household.shopping_add(fam, [{"name": p["name"], "qty": p.get("qty"), "unit": p.get("unit")}],
                                                  by=conn.user.id)
            elif op in ("check", "uncheck") and p.get("id") is not None:
                await self.household.shopping_set_checked(fam, int(p["id"]), op == "check")
            elif op == "remove" and p.get("id") is not None:
                await self.household.shopping_remove(fam, ids=[int(p["id"])])
            elif op == "clear_checked":
                await self.household.shopping_remove(fam, checked_only=True)
            elif op == "done":   # "Ho fatto la spesa": gli spuntati vanno in dispensa con la scadenza stimata
                moved = await self.household.shopping_done(fam, await self._today(conn))
                if not moved:
                    await conn.send(P.error("Spunta prima gli articoli presi", "nothing_checked", "shopping"))
                    return
                await self.hub.broadcast_family(fam, await self._pantry_env(fam))
            elif op == "from_plan":
                plan = await self.store.current_plan(conn.user.id, "nutrition", "active")
                tz = await self.store.timezone(conn.user.id, self.s.timezone)
                start = datetime.now(ZoneInfo(tz)).date()
                if plan and (plan["app"].get("startDate") or "") > start.isoformat():
                    start = date.fromisoformat(plan["app"]["startDate"])
                res = await self.household.shopping_from_plan(fam, plan["app"] if plan else None, start,
                                                              int(p.get("days") or 7), by=conn.user.id)
                if not plan:
                    await conn.send(P.error("Nessun programma alimentare attivo", "no_plan", "shopping"))
                elif not res["items"]:
                    await conn.send(P.error("Per quei giorni c'è già tutto in dispensa", "nothing_to_add", "shopping"))
            else:
                await conn.send(P.error("Operazione non valida", "bad_request", "shopping"))
                return
        except (TypeError, ValueError):
            await conn.send(P.error("Dati non validi", "bad_request", "shopping"))
            return
        await self.hub.broadcast_family(fam, await self._shopping_env(fam))

    # ------------------------------------------------------------------ studio (personale)
    async def _study_env(self, conn: Connection) -> dict:
        return P.envelope(P.STUDY_DATA, await self.study.app_data(conn.user.id, await self._today(conn)))

    async def _study_refresh(self, uid: str) -> None:
        tz = await self.store.timezone(uid, self.s.timezone)
        today = datetime.now(ZoneInfo(tz)).date()
        await self.hub.broadcast(uid, P.envelope(P.STUDY_DATA, await self.study.app_data(uid, today)))

    async def on_study(self, conn: Connection, env: dict) -> None:
        if self.study is None:
            await conn.send(P.error("Studio non disponibile", "unavailable", "study"))
            return
        if env["type"] == P.STUDY_REQUEST:
            await conn.send(await self._study_env(conn))
            return
        p, uid, today = env["payload"], conn.user.id, await self._today(conn)
        op = p.get("op")
        try:
            if op == "review":
                ok = await self.study.review(uid, int(p["cardId"]), bool(p.get("correct")), today) is not None
            elif op == "topic":
                ok = await self.study.set_topic(uid, int(p["pathId"]), int(p["idx"]), str(p["status"]), None)
            elif op == "archive":
                ok = await self.study.archive(uid, int(p["pathId"]))
            elif op == "delete":       # l'app ha già chiesto conferma
                ok = await self.study.delete_path(uid, int(p["pathId"]))
            elif op == "topic_delete":
                ok = await self.study.delete_topic(uid, int(p["pathId"]), int(p["idx"]))
            elif op == "card_delete":
                ok = await self.study.delete_card(uid, int(p["cardId"]))
            else:
                await conn.send(P.error("Operazione non valida", "bad_request", "study"))
                return
        except (KeyError, TypeError, ValueError):
            await conn.send(P.error("Dati non validi", "bad_request", "study"))
            return
        if not ok:
            await conn.send(P.error("Non trovato", "not_found", "study"))
            return
        # il ripasso a schede invia molte risposte di fila: la lista completa solo a fine sessione (finished)
        if op != "review" or p.get("finished"):
            await self.hub.broadcast(uid, await self._study_env(conn))

    # ------------------------------------------------------------------ salute (Health Connect)
    async def on_health(self, conn: Connection, env: dict) -> None:
        """Riepiloghi giornalieri dall'app; clear=true quando l'utente spegne la condivisione."""
        if self.health is None:
            return
        p, uid = env.get("payload") or {}, conn.user.id
        if p.get("clear"):
            await self.health.clear(uid)
            log.info("Dati salute di %s cancellati su richiesta", uid)
        else:
            days = p.get("days")
            if not isinstance(days, list):
                await conn.send(P.error("Dati non validi", "bad_request", "health"))
                return
            n = await self.health.save(uid, [d for d in days if isinstance(d, dict)])
            log.info("Health Connect %s: %d giorni", uid, n)
        if self.overview is not None:
            self.overview.invalidate(uid)

    # ------------------------------------------------------------------ officina (personale)
    async def _projects_env(self, uid: str) -> dict:
        return P.envelope(P.PROJECTS_DATA, await self.projects.app_data(uid))

    async def projects_refresh(self, uid: str) -> None:
        if self.projects is not None:
            await self.hub.broadcast(uid, await self._projects_env(uid))

    async def on_projects(self, conn: Connection, env: dict) -> None:
        if self.projects is None:
            await conn.send(P.error("Officina non disponibile", "unavailable", "projects"))
            return
        if env["type"] == P.PROJECTS_REQUEST:
            await conn.send(await self._projects_env(conn.user.id))
            return
        p, uid = env["payload"], conn.user.id
        op = p.get("op")
        try:
            pid = int(p["projectId"])
            if op == "step":
                ok = await self.projects.set_step(uid, pid, int(p["idx"]), bool(p.get("done")))
            elif op == "part":
                ok = await self.projects.update_part(uid, pid, int(p["partId"]), status=str(p["status"]))
            elif op == "status":
                ok = await self.projects.set_status(uid, pid, str(p["status"]))
            elif op == "delete":           # l'app ha già chiesto conferma
                ok = await self.projects.delete(uid, pid)
            elif op in ("part_delete", "step_delete", "note_delete", "drawing_delete"):
                what = op.split("_")[0]
                ok = await self.projects.delete_item(uid, pid, what, int(p["itemId"]))
            else:
                await conn.send(P.error("Operazione non valida", "bad_request", "projects"))
                return
        except (KeyError, TypeError, ValueError):
            await conn.send(P.error("Dati non validi", "bad_request", "projects"))
            return
        if not ok:
            await conn.send(P.error("Non trovato", "not_found", "projects"))
            return
        if self.overview is not None:
            self.overview.invalidate(uid)
        await self.hub.broadcast(uid, await self._projects_env(uid))

    # ------------------------------------------------------------------ eliminare un programma
    async def delete_plan(self, user_id: str, domain: str) -> bool:
        """Programma attivo e proposta in attesa → 'deleted'. A tutti i telefoni dell'utente: plan.deleted."""
        found = False
        for status in ("active", "proposed"):
            plan = await self.store.current_plan(user_id, domain, status)
            if plan:
                await self.store.set_plan_status(user_id, plan["id"], "deleted")
                found = True
        await self.hub.broadcast(user_id, P.envelope(P.PLAN_DELETED, {"domain": domain}))
        log.info("Programma %s di %s eliminato (%s)", domain, user_id, "c'era" if found else "non c'era")
        return found

    # ------------------------------------------------------------------ dispensa e codici a barre
    async def _today(self, conn: Connection) -> date:
        tz = await self.store.timezone(conn.user.id, self.s.timezone)
        return datetime.now(ZoneInfo(tz)).date()

    async def _pantry_env(self, family_id: str) -> dict:
        return P.envelope(P.PANTRY_DATA, {"items": await self.household.pantry(family_id)})

    async def on_pantry(self, conn: Connection, env: dict) -> None:
        from .household import estimate_expiry
        if self.household is None:
            await conn.send(P.error("Dispensa non disponibile", "unavailable", "pantry"))
            return
        fam, p, t = conn.user.family_id, env["payload"], env["type"]
        if t == P.PANTRY_REQUEST:
            await conn.send(await self._pantry_env(fam))
            return
        if t == P.PRODUCT_LOOKUP:
            if self.products is None:
                res = {"barcode": p.get("barcode"), "found": False, "source": "none"}
            else:
                res = await self.products.lookup(str(p.get("barcode") or ""), fam, await self._today(conn))
            await self.hub.reply(conn, P.envelope(P.PRODUCT_DATA, {"requestId": env.get("id"), **res}), durable=False)
            return
        op = p.get("op")
        try:
            if op == "add" and str(p.get("name") or "").strip():
                today = await self._today(conn)
                expires = p.get("expires") or None
                if expires:
                    expires = date.fromisoformat(expires).isoformat()
                est = expires is None
                await self.household.pantry_set(fam, [{
                    "name": p["name"], "qty": p.get("qty"), "unit": p.get("unit"), "barcode": p.get("barcode"),
                    "expires": expires or estimate_expiry(p["name"], today), "estimated": est,
                    "added": today.isoformat()}], "add")
                if p.get("barcode") and self.products is not None:
                    await self.products.remember(fam, str(p["barcode"]), p["name"], p.get("qty"), p.get("unit"))
                ok = True
            elif op == "set_expiry":
                ok = await self.household.pantry_edit(fam, int(p["id"]), expires=p.get("expires") or "")
            elif op == "set_qty":
                ok = await self.household.pantry_edit(fam, int(p["id"]), qty=float(p["qty"]))
            elif op == "remove":
                ok = await self.household.pantry_delete(fam, int(p["id"]))
            elif op == "consume":   # "usato/finito": toglie la quantità indicata o tutto
                item = next((x for x in await self.household.pantry(fam) if x["id"] == int(p["id"])), None)
                ok = item is not None
                if item and p.get("qty") and item["qty"] and item["qty"] > float(p["qty"]):
                    await self.household.pantry_edit(fam, item["id"], qty=item["qty"] - float(p["qty"]))
                elif item:
                    await self.household.pantry_delete(fam, item["id"])
            else:
                await conn.send(P.error("Operazione non valida", "bad_request", "pantry"))
                return
        except (KeyError, TypeError, ValueError):
            await conn.send(P.error("Dati non validi", "bad_request", "pantry"))
            return
        if not ok:
            await conn.send(P.error("Articolo non trovato", "not_found", "pantry"))
            return
        await self.hub.broadcast_family(fam, await self._pantry_env(fam))

    # ------------------------------------------------------------------ viaggi (condivisi in famiglia)
    async def _trips_env(self, conn: Connection) -> dict:
        tz = await self.store.timezone(conn.user.id, self.s.timezone)
        today = datetime.now(ZoneInfo(tz)).date()
        trips = await self.trips.all_full(conn.user.family_id, today=today)
        if self.documents is not None:   # controllo documenti fatto qui, in codice: solo verso l'app
            from .trips import doc_problems
            docs = [{"kind": d["kind"], "member": d["holder"], "expires": d["expires"]}
                    for d in await self.documents.visible(conn.user.family_id, conn.user.id, today) if d["expires"]]
            for t in trips:
                if t.get("end_date") and t.get("status") != "cancelled":
                    t["docWarnings"] = doc_problems(docs, t)
        return P.envelope(P.TRIP_DATA, {"trips": trips})

    # ---------- documenti personali (fuori dai modelli) ----------
    async def _documents_env(self, user) -> dict:
        tz = await self.store.timezone(user.id, self.s.timezone)
        today = datetime.now(ZoneInfo(tz)).date()
        return P.envelope(P.DOCUMENTS_DATA, await self.documents.app_data(user.family_id, user.id, today))

    async def _documents_refresh_family(self, family_id: str) -> None:
        """Ognuno riceve la SUA vista (i documenti non condivisi restano di chi li ha registrati)."""
        for conns in list(self.hub.conns.values()):
            for c in list(conns):
                if c.user.family_id == family_id:
                    await c.send(await self._documents_env(c.user))

    async def on_documents(self, conn: Connection, env: dict) -> None:
        if self.documents is None:
            await conn.send(P.error("Documenti non disponibili", "unavailable", "documents"))
            return
        if env["type"] == P.DOCUMENTS_REQUEST:
            await conn.send(await self._documents_env(conn.user))
            return
        fam, uid, p = conn.user.family_id, conn.user.id, env["payload"]
        try:
            if p.get("op") == "save":
                ok = await self.documents.save(fam, uid, dict(p.get("doc") or {})) is not None
            elif p.get("op") == "delete":
                ok = await self.documents.delete(fam, uid, int(p["id"]))
            else:
                await conn.send(P.error("Operazione non valida", "bad_request", "documents"))
                return
        except (KeyError, TypeError, ValueError):
            # niente dettagli nel log: il payload contiene dati personali
            await conn.send(P.error("Dati del documento non validi (intestatario e date yyyy-MM-dd)", "bad_request",
                                    "documents"))
            return
        if not ok:
            await conn.send(P.error("Documento non trovato o registrato da un altro membro", "not_found", "documents"))
            return
        await self._documents_refresh_family(fam)

    async def document_reminder(self, uid: str, title: str, body: str, doc_id: int) -> None:
        """Promemoria di scadenza: notifica + avviso all'app. NON va nella cronologia della chat."""
        await self.push(uid, title, body, tag="documents", dest="documents")   # apre la sezione Documenti
        await self.hub.broadcast(uid, P.envelope(P.DOCUMENTS_REMINDER, {"id": doc_id, "title": title, "text": body}))

    async def family_users(self, family_id: str) -> list[str]:
        return [u for u in await self.store.user_ids() if u.startswith(family_id + "_")]

    async def on_trip(self, conn: Connection, env: dict) -> None:
        if self.trips is None:
            await conn.send(P.error("Viaggi non disponibili", "unavailable", "trip"))
            return
        if env["type"] == P.TRIP_REQUEST:
            await conn.send(await self._trips_env(conn))
            return
        fam, p = conn.user.family_id, env["payload"]
        op = p.get("op")
        try:
            trip_id = int(p.get("tripId"))
            if op in ("check", "uncheck"):
                ok = await self.trips.checklist_set(fam, trip_id, int(p["id"]), op == "check")
            elif op == "add_check" and str(p.get("text") or "").strip():
                ok = await self.trips.checklist_add(fam, trip_id, [(p.get("category") or "Bagaglio", p["text"])]) >= 0
            elif op == "remove_check":
                ok = await self.trips.checklist_remove(fam, trip_id, int(p["id"]))
            elif op == "remove_item":
                ok = await self.trips.remove_item(fam, trip_id, int(p["id"]))
            elif op == "cancel_trip":
                ok = await self.trips.update(fam, trip_id, status="cancelled")
            else:
                await conn.send(P.error("Operazione non valida", "bad_request", "trip"))
                return
        except (KeyError, TypeError, ValueError):
            await conn.send(P.error("Viaggio o dati non validi", "bad_request", "trip"))
            return
        if not ok:
            await conn.send(P.error("Viaggio non trovato", "not_found", "trip"))
            return
        await self.hub.broadcast_family(fam, await self._trips_env(conn))

    # ------------------------------------------------------------------ posizione del telefono
    async def on_location(self, conn: Connection, env: dict) -> None:
        p = env["payload"]
        try:
            lat, lng = float(p["lat"]), float(p["lng"])
        except (KeyError, TypeError, ValueError):
            return
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return
        # ~100 m di precisione bastano al concierge: non si conserva di più
        await self.store.update_settings(conn.user.id, {"location": {
            "lat": round(lat, 3), "lng": round(lng, 3), "city": str(p.get("city") or "")[:80] or None,
            "ts": int(p.get("ts") or 0) or int(datetime.now().timestamp() * 1000)}})

    # ------------------------------------------------------------------ ricette dei pasti del programma
    async def on_recipe(self, conn: Connection, env: dict) -> None:
        import hashlib
        p = env["payload"]
        title = str(p.get("title") or "").strip()[:200]
        detail = (str(p.get("detail") or "").strip() or None)
        if detail:
            detail = detail[:1000]
        if not title:
            await conn.send(P.error("Pasto senza nome", "bad_request", "recipe"))
            return
        uid = conn.user.id
        profile = await self.store.profile(uid)
        # per utente: allergie e regime cambiano la ricetta
        key = "recipe:" + hashlib.sha256(f"{uid}|{title}|{detail}|{profile.get('allergies')}|"
                                         f"{profile.get('diet')}".encode()).hexdigest()
        data = await self.store.cache_get(key, 30 * 86_400_000)
        if data is None:
            try:
                r = await self.brain.recipe(title, detail, p.get("kcal"), profile_text(profile))
            except Exception:
                log.exception("Ricetta non generata")
                await self.hub.reply(conn, P.error("Non sono riuscito a preparare la ricetta, riprova tra poco",
                                                   "recipe_failed", "recipe"), durable=False)
                return
            data = {"title": r.title, "servings": r.servings, "minutes": r.minutes,
                    "ingredients": [i.model_dump() for i in r.ingredients], "steps": r.steps, "tips": r.tips}
            await self.store.cache_set(key, data)
        await self.hub.reply(conn, P.envelope(P.RECIPE_DATA, {"requestId": env.get("id"), **data}), durable=False)

    async def on_exercise(self, conn: Connection, env: dict) -> None:
        """"Come si fa?" per un esercizio del programma di allenamento → exercise.data (cache 30 giorni)."""
        import hashlib
        p = env["payload"]
        title = str(p.get("title") or "").strip()[:200]
        detail = (str(p.get("detail") or "").strip()[:1000] or None)
        if not title:
            await conn.send(P.error("Esercizio senza nome", "bad_request", "exercise"))
            return
        uid = conn.user.id
        profile = await self.store.profile(uid)
        # infortuni, livello e attrezzi cambiano la spiegazione
        key = "exercise:" + hashlib.sha256(f"{uid}|{title}|{detail}|{profile.get('injuries')}|"
                                           f"{profile.get('training_level')}|{profile.get('equipment')}".encode()).hexdigest()
        data = await self.store.cache_get(key, 30 * 86_400_000)
        if data is None:
            try:
                e = await self.brain.exercise(title, detail, profile_text(profile))
            except Exception:
                log.exception("Spiegazione esercizio non generata")
                await self.hub.reply(conn, P.error("Non sono riuscito a preparare la spiegazione, riprova tra poco",
                                                   "exercise_failed", "exercise"), durable=False)
                return
            data = e.model_dump()
            await self.store.cache_set(key, data)
        await self.hub.reply(conn, P.envelope(P.EXERCISE_DATA, {"requestId": env.get("id"), **data}), durable=False)

    # ------------------------------------------------------------------ connessione
    async def on_connect(self, conn: Connection) -> None:
        if self.google is not None:
            await conn.send(P.envelope(P.GOOGLE_STATUS, await self.google.auth.status(conn.user.id)))

    # ------------------------------------------------------------------ azioni con consenso
    async def on_action(self, conn: Connection, env: dict) -> None:
        from .actions import ConsentError
        p = env["payload"]
        pid = str(p.get("proposalId", ""))
        if self.actions is None:
            await conn.send(P.error("Azioni non disponibili", "unavailable"))
            return
        try:
            if env["type"] == P.ACTION_CONFIRM:
                act, result = await self.actions.confirm(pid, conn.user.id, p.get("consent") is True)
                if self.overview is not None:    # un evento in agenda, una prenotazione: il quadro cambia
                    self.overview.invalidate(conn.user.id)
                await self.store.log_event(conn.user.id, "action.done", {"kind": act.kind, "title": act.title,
                                                                          "status": result.get("status")})
            else:
                act = await self.actions.cancel(pid, conn.user.id)
                result = {"status": "cancelled", "message": "Annullato" + (
                    ": la bozza resta in Gmail" if act.kind == "email.send" else "")}
        except ConsentError as e:
            result = {"status": "failed", "message": str(e)}
        await self.hub.reply(conn, P.envelope(P.ACTION_RESULT, {"proposalId": pid, **result}))

    # ------------------------------------------------------------------ Google
    async def on_google(self, conn: Connection, env: dict) -> None:
        from alfred_google import GoogleNotConnected
        uid = conn.user.id
        if self.google is None:
            await conn.send(P.envelope(P.GOOGLE_STATUS, {"configured": False, "connected": False}))
            return
        if env["type"] == P.GOOGLE_CONNECT:
            try:
                await conn.send(P.envelope(P.GOOGLE_AUTH_URL, {"url": self.google.auth.start(uid)}))
            except GoogleNotConnected as e:
                await conn.send(P.error(str(e), "google_not_configured"))
            return
        if env["type"] == P.GOOGLE_DISCONNECT:
            await self.google.auth.disconnect(uid)
        await self.hub.broadcast(uid, P.envelope(P.GOOGLE_STATUS, await self.google.auth.status(uid)))

    async def on_google_connected(self, user_id: str, email: str | None, missing: list[str]) -> None:
        """Chiamata dalla pagina di ritorno OAuth: avvisa i telefoni dell'utente."""
        await self.hub.broadcast(user_id, P.envelope(P.GOOGLE_STATUS, await self.google.auth.status(user_id)))

    # ------------------------------------------------------------------ briefing
    async def on_briefing_config(self, conn: Connection, env: dict) -> None:
        p = env["payload"]
        cfg = {}
        for slot in ("morning", "evening"):
            c = p.get(slot) or {}
            t = str(c.get("time") or "")
            if t and not re.match(r"^\d{1,2}:\d{2}$", t):
                continue
            cfg[slot] = {"enabled": bool(c.get("enabled")), "time": t or ("07:30" if slot == "morning" else "21:00")}
        patch: dict = {"briefing": cfg}
        if "proactive" in p:   # interruttore "Suggerimenti di Alfred"
            patch["proactive"] = {"enabled": bool(p["proactive"])}
        await self.store.update_settings(conn.user.id, patch)

    async def deliver_briefing(self, user_id: str, kind: str, tz: str) -> str:
        from langchain_core.messages import AIMessage
        from .briefing import briefing_text
        data = await self.briefing.build(user_id, kind, tz)
        instruction = ("Scrivi il briefing del MATTINO per la giornata di oggi." if kind == "mattino" else
                       "Scrivi il briefing della SERA: com'è andata oggi e cosa c'è domani.")
        text = await self.brain.compose("briefing", instruction, briefing_text(data))
        label = self.registry.label("briefing")
        # prima la push, poi la chat: così l'app sa se la notifica è partita e, se no, la mostra lei
        pushed = await self.push(user_id, "Buongiorno" if kind == "mattino" else "Riepilogo della sera", text)
        env = P.envelope(P.CHAT_REPLY, {"text": text, "agent": label, "pushed": pushed, "notify": True})
        await self.hub.broadcast(user_id, env)
        try:  # nella cronologia: così si può rispondere al briefing ("spostami la riunione delle 10").
            # Stesso id e orario del messaggio all'app: riaprendo l'app non compare due volte
            await self.graph.aupdate_state({"configurable": {"thread_id": user_id}},
                                           {"messages": [AIMessage(content=text, name="briefing", id=env["id"],
                                                                   additional_kwargs={"ts": env["ts"]})]},
                                           as_node="finish")
        except Exception:
            log.exception("Briefing non salvato nella cronologia")
        log.info("Briefing %s consegnato a %s (push %s)", kind, user_id, "inviata" if pushed else "NON inviata")
        return text

    async def push(self, user_id: str, title: str, body: str, tag: str = "briefing", dest: str = "chat") -> bool:
        """True se almeno un telefono l'ha ricevuta da FCM. Il motivo di un mancato invio finisce nel log."""
        if self.fcm is None:
            log.warning("Push a %s non inviata: Firebase non configurato sul server (FIREBASE_SERVICE_ACCOUNT)", user_id)
            return False
        devices = await self.store.devices(user_id)
        if not devices:
            log.warning("Push a %s non inviata: nessun telefono registrato (l'app è compilata con "
                        "google-services.json e ha il permesso per le notifiche?)", user_id)
            return False
        short = body if len(body) <= 180 else body[:177].rsplit(" ", 1)[0] + "…"
        ok = False
        for d in devices:
            res = await self.fcm.send(d["token"], {"type": "chat", "title": title, "body": short, "dest": dest,
                                                   "tag": tag}, notify=True)
            ok = ok or res == "ok"
            if res == "unregistered":
                log.warning("Token FCM di %s scaduto: rimosso (l'app ne registrerà uno nuovo alla prossima apertura)",
                            user_id)
                await self.store.remove_device(d["token"])
        return ok

    # ------------------------------------------------------------------ moduli
    # ---------- resoconto mensile ----------
    async def on_reports(self, conn: Connection, env: dict) -> None:
        if self.reports is None:
            await conn.send(P.error("Resoconti non disponibili", "unavailable", "reports"))
            return
        uid = conn.user.id
        if env["type"] == P.REPORT_GENERATE:
            from .monthly import month_label, previous_month
            tz = await self.store.timezone(uid, self.s.timezone)
            month = str(env["payload"].get("month") or previous_month(datetime.now(ZoneInfo(tz)).date()))
            if not re.fullmatch(r"\d{4}-\d{2}", month):
                await conn.send(P.error("Mese non valido (AAAA-MM)", "bad_request", "reports"))
                return
            await conn.send(P.envelope(P.CHAT_TYPING, {"typing": True, "agent": "Resoconto"}))
            try:
                report = await self.reports.generate(uid, month, tz)
            finally:
                await conn.send(P.envelope(P.CHAT_TYPING, {"typing": False}))
            if report is None:
                await conn.send(P.error(f"Per {month_label(month)} non ci sono ancora dati (pasti, allenamenti o "
                                        "ripassi registrati)", "empty", "reports"))
            else:
                await self.deliver_report(uid, report, push=False)
        await conn.send(P.envelope(P.REPORTS_DATA, {"reports": await self.reports.list(uid)}))

    async def deliver_report(self, uid: str, report: dict, push: bool = True) -> None:
        """Card in chat + notifica; in cronologia il testo, così si può chiedere "come miglioro l'allenamento?"."""
        from langchain_core.messages import AIMessage
        env = P.envelope(P.REPORT_CARD, report)
        if push:
            await self.push(uid, f"📊 {report['title']}", " · ".join(s["label"] for s in report["sections"]) +
                            ": il resoconto del mese è pronto", tag="report", dest="reports")
        await self.hub.broadcast(uid, env)
        text = report["title"] + "\n\n" + "\n\n".join(f"{s['label']}: {s['text']}" for s in report["sections"])
        try:
            await self.graph.aupdate_state({"configurable": {"thread_id": uid}},
                                           {"messages": [AIMessage(content=text, name="alfred", id=env["id"],
                                                                   additional_kwargs={"ts": env["ts"]})]},
                                           as_node="finish")
        except Exception:
            log.exception("Resoconto non salvato nella cronologia")

    # ---------- ricerche approfondite ----------
    async def on_research(self, conn: Connection, env: dict) -> None:
        if self.researches is None:
            await conn.send(P.error("Ricerche non disponibili", "unavailable", "research"))
            return
        from .research import ResearchStore
        uid, t, p = conn.user.id, env["type"], env.get("payload") or {}
        if t == P.RESEARCH_REQUEST:
            items = [ResearchStore.app_item(r) for r in await self.researches.list(uid)]
            await conn.send(P.envelope(P.RESEARCH_LIST, {"researches": items}))
            return
        try:
            rid = int(p["id"])
        except (KeyError, TypeError, ValueError):
            await conn.send(P.error("Dati non validi", "bad_request", "research"))
            return
        r = await self.researches.get(uid, rid)
        if r is None:
            await conn.send(P.error("Ricerca non trovata", "not_found", "research"))
            return
        if t == P.RESEARCH_GET:
            await conn.send(P.envelope(P.RESEARCH_ITEM, ResearchStore.app_item(r, with_report=True)))
        elif p.get("op") == "delete":
            await self.researches.delete(uid, rid)
            items = [ResearchStore.app_item(x) for x in await self.researches.list(uid)]
            await self.hub.broadcast(uid, P.envelope(P.RESEARCH_LIST, {"researches": items}))
        elif p.get("op") == "save":                       # "Salva sul server" dall'app, anche dopo
            if r["status"] != "done":
                await conn.send(P.error("La ricerca non è ancora pronta", "bad_request", "research"))
                return
            await self.save_research_file(uid, r)
            r = await self.researches.get(uid, rid)
            await self.hub.broadcast(uid, P.envelope(P.RESEARCH_ITEM, ResearchStore.app_item(r, with_report=True)))
        else:
            await conn.send(P.error("Operazione non valida", "bad_request", "research"))

    async def save_research_file(self, uid: str, r: dict) -> str | None:
        """Rapporto come file .md: nel progetto dell'Officina indicato, altrimenti in progetti/<utente>/ricerche/."""
        from .project_files import slug
        date = datetime.fromtimestamp((r["finished"] or r["created"]) / 1000).strftime("%Y-%m-%d")
        name = f"{date}-{slug(r['title'] or r['question'], 'ricerca')}.md"
        path = None
        try:
            if r.get("project_id") and self.projects is not None and self.projects.files is not None:
                p = await self.projects.get(uid, int(r["project_id"]))
                if p is not None:
                    await self.projects.save_note(uid, p["id"], "nota", r["title"] or "Ricerca", r["report"],
                                                  "markdown", None, f"ricerche/{name}")
                    p = await self.projects.get(uid, p["id"])
                    path = f"progetti/{self.projects.files.relpath(uid, p, 'ricerche/' + name)}"
                    await self.projects_refresh(uid)
            if path is None and self.files_root is not None:
                import asyncio as _asyncio
                from .project_files import ProjectFiles
                folder = ProjectFiles(self.files_root).user_dir(uid) / "ricerche"

                def write():
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / name).write_text(r["report"], encoding="utf-8")
                await _asyncio.to_thread(write)
                path = f"progetti/{folder.relative_to(self.files_root)}/{name}"
        except Exception:  # noqa: BLE001
            log.exception("Rapporto della ricerca %s non salvato su file", r["id"])
            return None
        if path:
            await self.researches.update(r["id"], file_path=path)
        return path

    async def research_progress(self, uid: str, r: dict) -> None:
        from .research import ResearchStore
        await self.hub.broadcast(uid, P.envelope(P.RESEARCH_ITEM, ResearchStore.app_item(r)))

    async def deliver_research(self, uid: str, r: dict) -> None:
        """Ricerca finita: file (se chiesto), notifica, card in chat, sintesi in cronologia."""
        from langchain_core.messages import AIMessage
        from .research import ResearchStore
        if r["status"] == "done" and r["save_file"]:
            await self.save_research_file(uid, r)
            r = await self.researches.get(uid, r["id"]) or r
        item = ResearchStore.app_item(r)
        env = P.envelope(P.RESEARCH_CARD, item)
        if r["status"] == "done":
            where = f" · salvata in {r['file_path']}" if r.get("file_path") else ""
            await self.push(uid, f"🔎 {r['title']}", (r["summary"] or "La ricerca è pronta") + where,
                            tag="research", dest="research")
            text = (f"Ricerca pronta: {r['title']}\n\n{r['summary'] or ''}\n\n"
                    f"(Rapporto completo con {len(r['sources'])} fonti nella sezione Ricerche"
                    + (f"; file sul server: {r['file_path']}" if r.get("file_path") else "") + ".)\n\n"
                    + (r["report"] or "")[:6000])
        else:
            await self.push(uid, "🔎 Ricerca non riuscita", r.get("error") or "Riprova più tardi",
                            tag="research", dest="research")
            text = f"La ricerca «{r['question'][:80]}» non è riuscita: {r.get('error') or 'errore'}."
        await self.hub.broadcast(uid, env)
        try:     # in cronologia: così "approfondisci il punto 2" funziona
            await self.graph.aupdate_state({"configurable": {"thread_id": uid}},
                                           {"messages": [AIMessage(content=text, name="alfred", id=env["id"],
                                                                   additional_kwargs={"ts": env["ts"]})]},
                                           as_node="finish")
        except Exception:  # noqa: BLE001
            log.exception("Ricerca non salvata nella cronologia")

    # ---------- ricettario di famiglia ----------
    async def _recipes_env(self, family_id: str) -> dict:
        return P.envelope(P.RECIPES_DATA, await self.cookbook.app_data(family_id))

    async def on_recipes(self, conn: Connection, env: dict) -> None:
        if self.cookbook is None:
            await conn.send(P.error("Ricettario non disponibile", "unavailable", "recipes"))
            return
        fam = conn.user.family_id
        if env["type"] == P.RECIPES_REQUEST:
            await conn.send(await self._recipes_env(fam))
            return
        p = env["payload"]
        op = p.get("op")
        try:
            if op in ("save", "unsave"):
                ok = await self.cookbook.set_saved(fam, int(p["id"]), op == "save", conn.user.id)
            elif op == "delete":
                ok = await self.cookbook.delete(fam, int(p["id"]))
            elif op == "add":   # ⭐ sulla ricetta di un pasto del programma: entra già salvata
                ok = bool(await self.cookbook.add(fam, dict(p.get("recipe") or {}), source="programma",
                                                  saved_by=conn.user.id))
            elif op == "to_shopping":
                from .cookbook import missing_ingredients
                r = await self.cookbook.get(fam, int(p["id"]))
                if r is None or self.household is None:
                    ok = False
                else:
                    from .household import parse_ingredients
                    miss = missing_ingredients(r, await self.household.pantry(fam))
                    items = []
                    for i in miss:   # "zucchine" + "300 g" → qty 300, unit g (quantità vaghe: solo il nome)
                        parsed = parse_ingredients(f"{i['name']} {i['quantity']}".strip())
                        items.append(parsed[0] if parsed and parsed[0].get("qty") else {"name": i["name"]})
                    n = await self.household.shopping_add(fam, items, source="ricetta", by=conn.user.member_id)
                    await self.hub.broadcast_family(fam, await self._shopping_env(fam))
                    await conn.send(P.error(
                        f"Aggiunti alla spesa: {', '.join(i['name'] for i in miss)}" if n else
                        "Hai già tutto in dispensa", "info", "recipes"))
                    return
            else:
                await conn.send(P.error("Operazione non valida", "bad_request", "recipes"))
                return
        except (KeyError, TypeError, ValueError) as e:
            await conn.send(P.error(str(e) if isinstance(e, ValueError) and str(e) else "Dati della ricetta non validi",
                                    "bad_request", "recipes"))
            return
        if not ok:
            await conn.send(P.error("Ricetta non trovata", "not_found", "recipes"))
            return
        await self.hub.broadcast_family(fam, await self._recipes_env(fam))

    # ---------- cronologia della chat (l'app la chiede quando riparte con la chat vuota) ----------
    async def on_chat_history(self, conn: Connection, limit: int = 40, since: int | None = None,
                              before: int | None = None) -> None:
        """Messaggi della conversazione, come li vede Alfred (il contesto aggiunto ai messaggi non è nella
        cronologia). L'app chiede quelli di oggi (`since`); "messaggi precedenti" chiede quelli prima di `before`.
        I messaggi senza orario (salvati prima che il server li datasse) contano come più vecchi di tutto."""
        from langchain_core.messages import AIMessage, HumanMessage
        try:
            state = await self.graph.aget_state({"configurable": {"thread_id": conn.user.id}})
            msgs = list((state.values or {}).get("messages") or [])
        except Exception:
            log.exception("Cronologia della chat non disponibile")
            msgs = []
        out = []
        visible = [m for m in msgs if isinstance(m, (AIMessage, HumanMessage))
                   and isinstance(m.content, str) and m.content.strip()]
        ts_of = lambda m: int((m.additional_kwargs or {}).get("ts") or 0)   # noqa: E731
        older = []
        if since is not None:
            older = [m for m in visible if ts_of(m) < since]
            visible = [m for m in visible if ts_of(m) >= since]
        if before is not None:
            visible = [m for m in visible if ts_of(m) < before]
        has_more = len(visible) > limit or bool(older)
        shown = visible[-limit:]
        rated: dict[str, int] = {}
        if _traces_on(self):
            try:
                rated = await self.traces.ratings(conn.user.id, [m.id for m in shown
                                                                 if isinstance(m, AIMessage) and m.id])
            except Exception:  # noqa: BLE001 — senza giudizi la cronologia resta valida
                log.exception("Giudizi non letti")
        for i, m in enumerate(shown):
            text = m.content
            mine = isinstance(m, HumanMessage)
            name = getattr(m, "name", None) or "alfred"
            agent = None if mine else (self.registry.label(name) if name in self.registry.experts else "Alfred")
            out.append({"id": m.id or f"h{i}", "fromMe": mine, "text": text, "agent": agent,
                        "ts": int((m.additional_kwargs or {}).get("ts") or 0),
                        # valutabile solo se il server ha la traccia; rating = giudizio già dato
                        "rateable": (not mine) and m.id in rated, "rating": rated.get(m.id, 0)})
        await conn.send(P.envelope(P.CHAT_HISTORY, {"messages": out, "hasMore": has_more}))

    async def on_chat_clear(self, conn: Connection) -> None:
        """Nuova conversazione: via i messaggi dalla cronologia (Alfred non li vede più). Profilo, ricordi,
        programmi, abitudini e tutto il resto restano."""
        from langchain_core.messages import RemoveMessage
        from langgraph.graph.message import REMOVE_ALL_MESSAGES
        await self.graph.aupdate_state({"configurable": {"thread_id": conn.user.id}},
                                       {"messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES)]}, as_node="finish")
        log.info("Conversazione azzerata per %s", conn.user.id)
        await self.hub.broadcast(conn.user.id, P.envelope(P.CHAT_CLEARED, {}))

    # ---------- peso, altezza, BMI e fabbisogno ----------
    async def _body_env(self, uid: str) -> dict:
        from .bmi import compute
        p = await self.store.profile(uid)
        since = int((datetime.now() - timedelta(days=365)).timestamp() * 1000)
        history = []
        for e in await self.store.events(uid, "body.weight", since):
            day = datetime.fromtimestamp(e["ts"] / 1000).date().isoformat() if e.get("ts") else None
            if day and e.get("weightKg"):
                if history and history[-1]["date"] == day:
                    history[-1]["weightKg"] = e["weightKg"]   # più pesate nello stesso giorno: vale l'ultima
                else:
                    history.append({"date": day, "weightKg": e["weightKg"]})
        r = compute(p.get("weight_kg"), p.get("height_cm"), p.get("age"))
        return P.envelope(P.BODY_DATA, {
            "weightKg": p.get("weight_kg"), "heightCm": p.get("height_cm"), "age": p.get("age"),
            "sex": p.get("sex"), "activityLevel": p.get("activity_level"), "goal": p.get("goal"),
            **(r.to_dict() if r else {}), "history": history[-30:], **kcal_need(p)})

    async def on_body(self, conn: Connection, env: dict) -> None:
        uid = conn.user.id
        if env["type"] == P.BODY_UPDATE:
            p = env["payload"]
            patch: dict = {}
            try:
                if p.get("weightKg") is not None:
                    w = round(float(p["weightKg"]), 1)
                    if not 20 <= w <= 400:
                        raise ValueError
                    patch["weight_kg"] = w
                if p.get("heightCm") is not None:
                    h = int(round(float(p["heightCm"])))
                    if not 100 <= h <= 250:
                        raise ValueError
                    patch["height_cm"] = h
                if p.get("age") is not None:
                    a = int(p["age"])
                    if not 10 <= a <= 110:
                        raise ValueError
                    patch["age"] = a
                for key, field, allowed in (("sex", "sex", ("M", "F")), ("activityLevel", "activity_level", ACTIVITY_LEVELS),
                                            ("goal", "goal", ("dimagrimento", "mantenimento", "ipertrofia"))):
                    if p.get(key) is not None:
                        if p[key] not in allowed:
                            raise ValueError
                        patch[field] = p[key]
            except (TypeError, ValueError):
                await conn.send(P.error("Dati non validi (peso 20-400 kg, altezza 100-250 cm, età 10-110)",
                                        "bad_request", "body"))
                return
            if patch:
                await self.store.update_profile(uid, patch)
                if "weight_kg" in patch:
                    await self.store.log_event(uid, "body.weight", {"weightKg": patch["weight_kg"]}, "nutrition")
        await self.hub.broadcast(uid, await self._body_env(uid))

    async def log_meal_from_chat(self, uid: str, description: str, days_ago: int, planned_meal: str | None) -> str:
        """Tool meal_add: stima il pasto descritto e lo manda all'app, che lo salva nel diario locale
        (fonte dei dati dei pasti) e rimanda meal.log, così l'evento resta uno solo."""
        tz = await self.store.timezone(uid, self.s.timezone)
        day = datetime.now(ZoneInfo(tz)).date() - timedelta(days=days_ago)
        try:
            r = await self.food.analyze(uuid.uuid4().hex, {"text": description})
        except Exception as e:
            log.warning("Stima del pasto dalla chat fallita: %s", e)
            return "Non sono riuscito a stimare il pasto adesso: riprova o aggiungilo a mano dall'app."
        if not r.items:
            return "Non ho capito cosa hai mangiato: fammi un esempio con gli alimenti."
        items = [asdict(i) for i in r.items]
        await self.hub.broadcast(uid, P.envelope(P.MEAL_ADD, {
            "title": description.strip()[:80], "items": items, "kcal": r.totalKcal,
            "date": day.isoformat(), "plannedTitle": planned_meal}))
        parts = ", ".join(f"{i['name']} {i.get('grams') or '?'} g" for i in items)
        when = "oggi" if days_ago == 0 else "ieri" if days_ago == 1 else day.strftime("%d/%m")
        return (f"Registrato nel diario di {when}: circa {r.totalKcal} kcal ({parts}). "
                "È una stima da porzioni tipiche: se le quantità erano diverse l'utente può correggerla dall'app.")

    async def on_food(self, conn: Connection, env: dict) -> None:
        if self.food is None:
            await self.hub.reply(conn, P.error("Analisi delle foto non attiva sul server", "unavailable", "food"))
            return
        reply = await handle_food_analyze(env, self.food)
        await self.hub.reply(conn, reply)

    async def on_workout(self, conn: Connection, env: dict) -> None:
        uid = conn.user.id
        profile = await self.store.profile(uid)
        reply = await handle_workout_session(env, coach_fn=self.brain.coach,
                                             default_weight_kg=profile.get("weight_kg"))
        await self.hub.reply(conn, reply)
        if reply["type"] == "workout.result":
            p = env["payload"]
            await self.store.log_event(uid, "workout.session", {
                "sessionId": p.get("sessionId"), "planId": p.get("planId"), "date": p.get("date"),
                "exercise": p.get("exercise"), "title": p.get("title"), "durationSec": p.get("durationSec"),
                "sets": p.get("sets"), "kcal": reply["payload"].get("kcal")}, "training")

    async def on_concierge(self, conn: Connection, env: dict) -> None:
        if self.concierge is None:
            await conn.send(P.error("Concierge non configurato", "unavailable", "concierge"))
            return
        if env["type"] == "concierge.request" and not env["payload"].get("city"):
            env["payload"]["city"] = (await self.store.profile(conn.user.id)).get("city") or self.s.default_city
        reply = await self.concierge.handle(env, conn.user.id)
        if reply:
            await self.hub.reply(conn, reply, durable=env["type"] != "concierge.request")
