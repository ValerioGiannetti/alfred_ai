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
from .plans import (DAYS, ExpertOut, PlanOut, apply_update, effective_start, move_day, new_plan_id, next_date,
                    norm_day, plan_digest, session_time, to_app_plan)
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


class _BackgroundConn(Connection):
    """Connessione finta per il lavoro in background (regole, revisione): non ha un telefono suo, quindi
    Hub.reply consegna ai telefoni collegati dell'utente o mette in coda."""

    def __init__(self, user):
        super().__init__(self._nothing, user, device="background")
        self.open = False

    @staticmethod
    async def _nothing(_text: str) -> None:
        return None

    async def send(self, env: dict) -> bool:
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


_DONE_CLAIM = re.compile(r"\b(?:(?:è|sono|ho|l'ho|li ho|la ho)\s+(?:stat[oaie]\s+)?)?(?:eliminat|cancellat|rimoss|"
                         r"inviat|spedit|prenotat|riavviat|aggiunt[oaie] (?:al|in) calendario|fatto)\w*",
                         re.I)


# "tra poco arriva la risposta", "sta controllando", "le farò sapere": promesse di una risposta futura
_PROMISE = re.compile(r"\b(?:(?:tra poco|a breve|presto) (?:arriv\w*|le arriv\w*|ti arriv\w*|avr\w*|ricev\w*|"
                      r"la risposta|le (?:dico|scrivo)|ti (?:dico|scrivo))|appena (?:ha|avrà) finito|"
                      r"le farò sapere|ti farò sapere|ti faccio sapere|le faccio sapere|ti arriverà|le arriverà|"
                      r"arriverà la risposta|sta (?:già )?(?:controllando|verificando|lavorando|guardando)|"
                      r"(?:ho|abbiamo) (?:ingaggiato|coinvolto|incaricato))\b", re.I)


def honest_reply(text: str, turn) -> str:
    """Il modello a volte dice "fatto" quando l'azione aspetta ancora la conferma (o è stata rifiutata).
    Se succede, la risposta lo dice chiaramente: l'utente non deve credere fatta una cosa che non lo è."""
    if not text or not _DONE_CLAIM.search(text):
        return text
    pending = getattr(turn, "pending_actions", None) or []
    refused = getattr(turn, "refused_actions", None) or []
    if pending and not re.search(r"conferm", text, re.I):
        return (text.rstrip() + "\n\n⚠️ Non è ancora fatto: conferma «" + "», «".join(pending)
                + "» con un tocco sulla card qui sotto.")
    if refused and not pending:
        return (text.rstrip() + "\n\n⚠️ In realtà non ho cancellato nulla: per eliminare scrivimi esplicitamente "
                "«elimina …» con il nome.")
    return text


def _f(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _scan_list(rows: list[dict]) -> list[dict]:
    """Per l'app: numeri e nomi dei file (si scaricano da /files/body/{id}/{file})."""
    out = []
    for r in rows:
        res = r["result"]
        out.append({"id": r["id"], "created": r["created"], "measures": r["measures"], "files": r["files"],
                    "bodyFat": res.get("grasso_percento"), "fatKg": res.get("massa_grassa_kg"),
                    "leanKg": res.get("massa_magra_kg"), "bmi": res.get("bmi"), "tdee": res.get("fabbisogno_kcal"),
                    "plan": res.get("piano"), "warnings": res.get("avvisi", []),
                    "circumferences": res.get("circonferenze_cm"), "vision": r.get("vision"),
                    "delta": res.get("rispetto_alla_scansione_precedente"), "scan3d": res.get("scansione_3d")})
    return out


class AlfredService:
    def __init__(self, settings, store, memory, registry, brain, graph, concierge=None, food_analyzer=None,
                 *, google=None, actions=None, briefing=None, fcm=None, household=None, trips=None, products=None,
                 study=None, documents=None, cookbook=None, projects=None, health=None, traces=None,
                 contacts=None):
        self.s = settings
        self.store = store
        self.memory = memory
        self.registry = registry
        self.brain = brain
        self.graph = graph
        self.concierge = concierge
        self.food = food_analyzer
        self.bodyscans = None        # BodyStore, impostato all'avvio
        self.autonomy = None         # autorizzazioni permanenti + registro (autonomy.py)
        self.triggers = None         # regole «quando… allora…» (triggers.py)
        self.review = None           # revisione notturna (review.py)
        self.routine = None          # abitudini notate → regole proposte (routine_miner.py)
        self.body_vision = None      # async (immagini) -> dict, riusa la visione delle foto del cibo
        self.google = google
        self.actions = actions
        self.briefing = briefing
        # quadro della giornata per tutti gli esperti (dati in codice, cache di qualche minuto)
        from .overview import DayOverview
        self.contacts = contacts     # rubrica del telefono: ricerca su richiesta + compleanni (contacts.py)
        self.overview = (DayOverview(briefing, health=health, projects=projects, contacts=contacts)
                         if briefing is not None else None)
        self.projects = projects     # Officina: progetti personali
        self.health = health         # riepiloghi da Health Connect (solo se l'utente li condivide)
        self.traces = traces         # tracce e giudizi per addestrare gli esperti (traces.py)
        self.researches = None       # ricerche approfondite (research.py), collegate all'avvio
        self.business_plans = None   # piani di business salvati (business_plans.py)
        self.threads = None          # fili aperti delle conversazioni (threads.py), card «Riprendi»
        self.leads = None            # clienti potenziali (leads.py), sezione Clienti
        self.income = None           # seconda entrata (side_income.py)
        self.thread_tracker = None   # scrive i fili quando un argomento si chiude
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
        elif t in (P.FOOD_ANALYZE, P.FOOD_CORRECTION):
            self._spawn(self.on_food(conn, env))
        elif t == P.USAGE_REQUEST:
            self._spawn(self.on_usage(conn, env))
        elif t in (P.AUTONOMY_REQUEST, P.AUTONOMY_UNDO, P.AUTONOMY_RULE, P.TRIGGER_UPDATE, P.LESSON_UPDATE,
                   P.ROUTINE_UPDATE):
            self._spawn(self.on_autonomy(conn, env))
        elif t in (P.GOALS_REQUEST, P.GOALS_ACTION):
            self._spawn(self.on_goals(conn, env))
        elif t in (P.BODYSCAN_RUN, P.BODYSCAN_LIST, P.BODYSCAN_DELETE):
            self._spawn(self.on_bodyscan(conn, env))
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
        elif t in (P.CONTACTS_RESULT, P.CONTACTS_SYNC):
            await self.on_contacts(conn, env)
        elif t in (P.DEVICE_RESULT, P.DEVICE_SETTINGS, P.PLACE_EVENT, P.APP_NOTIFICATION):
            await self.on_device(conn.user.id, t, env["payload"])
        elif t == P.CHAT_FEEDBACK:
            await self.on_feedback(conn, env)
        elif t in (P.RESEARCH_REQUEST, P.RESEARCH_GET, P.RESEARCH_UPDATE):
            await self.on_research(conn, env)
        elif t == P.INCOME_REQUEST:
            await conn.send(P.envelope(P.INCOME_DATA, await self.income.app_data(conn.user.id) if self.income
                                       else {"profile": None, "ideas": [], "months": [], "verdict": ""}))
        elif t in (P.LEADS_REQUEST, P.LEADS_UPDATE):
            await self.on_leads(conn, env)
        elif t in (P.THREADS_REQUEST, P.THREADS_UPDATE):
            await self.on_threads(conn, env)
        elif t in (P.BUSINESS_REQUEST, P.BUSINESS_GET, P.BUSINESS_UPDATE):
            await self.on_business(conn, env)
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
        image = p.get("image") if isinstance(p.get("image"), str) else None     # foto in chat (photo.py)
        if not text and not image:
            return
        user = conn.user
        if msg_id:
            if msg_id in self.seen[user.id]:
                log.info("Messaggio %s già elaborato: solo conferma", msg_id)
                return
            self.seen[user.id].append(msg_id)
        async with self.user_locks[user.id]:
            await conn.send(P.envelope(P.CHAT_TYPING, {"typing": True, "agent": self.registry.orchestrator.label}))
            if image:
                # la foto la guarda il modello di visione; da qui in poi è un messaggio normale con la descrizione
                from .photo import PhotoError, attach_description
                reader = getattr(self, "photo", None)
                try:
                    if reader is None:
                        raise PhotoError("lettura delle foto non attiva sul server")
                    desc = await reader.describe(image, str(p.get("mime") or "image/jpeg"),
                                                 text or "Cos'è questo?")
                except PhotoError as e:
                    log.warning("Foto di %s non letta: %s", user.id, e)
                    await self.hub.reply(conn, P.envelope(P.CHAT_REPLY, {
                        "text": f"Non riesco a guardare la foto adesso ({e}). Riprova tra poco o descrivimela.",
                        "agent": self.registry.orchestrator.label, "replyTo": msg_id}))
                    await conn.send(P.envelope(P.CHAT_TYPING, {"typing": False}))
                    return
                text = attach_description(text, desc)
            if not image and getattr(self, "routine", None) is not None:   # abitudini (routine_miner.py)
                self._spawn(self.routine.record_chat(user.id, text))
            try:
                if self.traces is not None:   # "no, intendevo…": la risposta di prima non andava
                    await self.traces.mark_correction(conn.user.id, text)
                results, turn = await self._run_turn(conn, text, msg_id, voice=p.get("source") == "voice")
                # prima le tracce, poi le risposte: un 👍 dato subito deve trovare la traccia già salvata
                await self._save_traces(conn.user.id, text, results)
                await self._deliver(conn, results, turn, msg_id)
                await self.keep_promise(user.id, text, results, turn)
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
        if self.thread_tracker is not None:   # fili aperti: la nota si scrive quando l'argomento cambia
            try:
                await self.thread_tracker.add(user.id, text, results)
            except Exception:  # noqa: BLE001
                log.exception("Filo della conversazione non aggiornato")

    async def _run_turn(self, conn: Connection, text: str, msg_id: str | None, voice: bool,
                        from_trigger: bool = False):
        user = conn.user
        profile = await self.store.profile(user.id)
        ctx, domain_ctx = await self._context(user.id, profile, text, voice)
        turn = Turn(user_id=user.id, profile=profile, default_city=self.s.default_city,
                    tz=await self.store.timezone(user.id, self.s.timezone),
                    location=(await self.store.settings(user.id)).get("location"), household=user.family_id,
                    user_text=text, from_trigger=from_trigger, voice=voice)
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
                         "salvato e dove in parole semplici (es. \"il firmware è nella cartella del progetto\"). È una "
                         "conversazione parlata che continua: tono naturale, come chi parla in cuffia, senza saluti a "
                         "ogni risposta e senza chiudere con \"posso fare altro?\" (l'utente può continuare a parlare "
                         "senza ridire Alfred). Notizie o elenchi lunghi: le 3 più importanti in una frase ciascuna, poi "
                         "offri di approfondire una. Se la domanda dipende dalla risposta precedente (\"e domani?\", "
                         "\"la seconda\"), collegala alla cronologia.")
        parts.append("## Profilo dell'utente\n" + profile_text(profile))
        from .skills import address_line
        parts.append("## Come rivolgerti\n" + address_line(profile))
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
        if self.threads is not None:
            try:
                from .threads import context_text
                th = context_text(await self.threads.open(user_id, limit=3))
            except Exception:  # noqa: BLE001
                log.exception("Fili aperti non letti")
                th = ""
            if th:
                parts.append(th)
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
                shown = honest_reply(r["message"], turn)
                if shown != r["message"] and self.traces is not None and r.get("trace"):
                    try:   # per la revisione notturna: aveva detto "fatto" senza esserlo
                        await self.traces.mark_signal(conn.user.id, r["id"], "overclaim")
                    except Exception:  # noqa: BLE001
                        log.exception("Segnale overclaim non salvato")
                payload = {"text": shown, "agent": r["label"], "replyTo": msg_id,
                           "rateable": _traces_on(self) and bool(r.get("trace"))}
                if getattr(turn, "voice", False):   # messaggio vocale: il telefono legge la versione breve
                    from .voice import spoken_text
                    payload["speak"] = spoken_text(shown)
                await self.hub.reply(conn, P.envelope(P.CHAT_REPLY, payload, r.get("id")))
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
        if turn.study_pdf is not None:      # il Tutor ha preparato il PDF del corso o una scheda di esercizi
            await self.hub.reply(conn, P.envelope(P.STUDY_PDF, turn.study_pdf))
        if turn.business_plan is not None:  # piano di business salvato: card in chat (Apri · PDF)
            await self.hub.reply(conn, P.envelope(P.BUSINESS_CARD, turn.business_plan))
            if self.business_plans is not None:
                from .business_plans import BusinessPlans
                items = [BusinessPlans.app_item(x) for x in await self.business_plans.list(conn.user.id)]
                await self.hub.broadcast(conn.user.id, P.envelope(P.BUSINESS_LIST, {"plans": items}))
        if turn.study_changed and self.study is not None:
            await self.hub.broadcast(conn.user.id, await self._study_env(conn))
        if turn.projects_changed and self.projects is not None:
            await self.hub.broadcast(conn.user.id, await self._projects_env(conn.user.id))
        if turn.pantry_changed and self.household is not None:
            await self.hub.broadcast_family(conn.user.family_id, await self._pantry_env(conn.user.family_id))
        if turn.trips_changed and self.trips is not None:
            await self.hub.broadcast_family(conn.user.family_id, await self._trips_env(conn))
        for a in turn.auto_actions:   # fatte da sole grazie a un'autorizzazione: card con "Annulla"
            await self.hub.reply(conn, P.envelope(P.AUTONOMY_DONE, a))
        if turn.auto_actions and self.autonomy is not None:
            if self.overview is not None:
                self.overview.invalidate(conn.user.id)
            await self.hub.broadcast(conn.user.id, await self._autonomy_env(conn.user.id))
        for env in turn.proposals:  # proposte da confermare con un tocco: in coda se il telefono si è scollegato
            await self.hub.reply(conn, env)                # (la card mostra la scadenza; scaduta, non esegue)
        for env in plan_envs:  # i piani vanno a tutti i telefoni dell'utente
            await self.hub.broadcast(conn.user.id, env)

    async def _apply_plan(self, user_id: str, domain: str, out: ExpertOut) -> dict | None:
        profile = await self.store.profile(user_id)
        weight = profile.get("weight_kg")
        if out.plan_action == "update":
            if domain == "training":
                await self.revert_temp_moves(user_id)    # prima rimetti a posto gli spostamenti già scaduti
            base = (await self.store.current_plan(user_id, domain, "active")
                    or await self.store.current_plan(user_id, domain, "proposed"))
            if base is not None:
                before = PlanOut(**base["source"])
                plan = apply_update(before, out)
                source = plan.model_dump()
                temp = list(base["source"].get("_temp_moves") or [])
                if out.move_days:
                    today = datetime.now(ZoneInfo(await self.store.timezone(user_id, self.s.timezone))).date()
                    old = {norm_day(d.day): d for d in before.days}
                    for mv in out.move_days:
                        a, b = norm_day(mv.from_day), norm_day(mv.to_day)
                        if mv.only_this_week and a and b:
                            # dopo la sessione spostata la scheda torna com'era: si rifà lo scambio al contrario
                            last = max(next_date(a, today), next_date(b, today))
                            temp.append({"from": b, "to": a, "time": session_time(old.get(a)),
                                         "time_back": session_time(old.get(b)),
                                         "revert_on": (last + timedelta(days=1)).isoformat()})
                if temp:
                    source["_temp_moves"] = temp
                # stesso id: se il programma è attivo l'app aggiorna i contenuti senza chiedere conferma
                app = to_app_plan(plan, domain, base["id"], base["status"], weight)
                await self.store.save_plan(user_id, domain, base["id"], base["status"], source, app)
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

    async def revert_temp_moves(self, user_id: str, today: date | None = None) -> bool:
        """Spostamenti "solo per questa settimana": passato il giorno della sessione, la scheda torna com'era e
        l'app riceve il programma aggiornato. Ritorna True se ha cambiato qualcosa."""
        base = await self.store.current_plan(user_id, "training", "active")
        moves = (base or {}).get("source", {}).get("_temp_moves") or []
        if not moves:
            return False
        today = today or datetime.now(ZoneInfo(await self.store.timezone(user_id, self.s.timezone))).date()
        due = [m for m in moves if m["revert_on"] <= today.isoformat()]
        if not due:
            return False
        plan = PlanOut(**base["source"])
        by_day = {norm_day(d.day): d for d in plan.days}
        for m in due:
            move_day(by_day, m["from"], m["to"], m.get("time"))
            if m.get("time_back") and m["from"] != m["to"]:   # la sessione tornata al suo posto riprende il suo orario
                move_day(by_day, m["from"], m["from"], m["time_back"])
        plan.days = [by_day[d] for d in DAYS if d in by_day]
        source = plan.model_dump()
        rest = [m for m in moves if m not in due]
        if rest:
            source["_temp_moves"] = rest
        profile = await self.store.profile(user_id)
        app = to_app_plan(plan, "training", base["id"], base["status"], profile.get("weight_kg"))
        await self.store.save_plan(user_id, "training", base["id"], base["status"], source, app)
        await self.hub.broadcast(user_id, P.envelope(P.PLAN_DATA, app))
        if self.overview is not None:
            self.overview.invalidate(user_id)
        log.info("Scheda di %s: rimessi a posto %d spostamenti temporanei", user_id, len(due))
        return True

    async def revert_all_temp_moves(self) -> int:
        """Per il controllo periodico: tutti gli utenti con spostamenti temporanei."""
        cur = await self.store.db.execute("SELECT DISTINCT user_id FROM plans WHERE domain='training' AND "
                                          "status='active' AND source LIKE '%_temp_moves%'")
        n = 0
        for (uid,) in await cur.fetchall():
            try:
                n += int(await self.revert_temp_moves(uid))
            except Exception:  # noqa: BLE001
                log.exception("Spostamenti temporanei non ripristinati per %s", uid)
        return n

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
            if domain == "training":
                await self.revert_temp_moves(uid)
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
            elif op == "exercise_delete":
                ok = await self.study.delete_exercise(uid, int(p["exerciseId"]))
            elif op == "session_start":      # modalità ripasso: oggi | tutto | errori | esame
                topics = [int(x) for x in p.get("topics") or []] or None
                sess = await self.study.start_session(uid, int(p["pathId"]) if p.get("pathId") else None,
                                                      str(p.get("mode") or "oggi"), today, topics,
                                                      int(p["limit"]) if p.get("limit") else None)
                await conn.send(P.envelope(P.STUDY_SESSION, sess))
                return
            elif op == "answer":
                ok = await self.study.answer(uid, int(p["sessionId"]), str(p["item"]), int(p["itemId"]),
                                             bool(p.get("correct")), today)
                if ok:
                    return
            elif op == "session_finish":
                rep = await self.study.finish_session(uid, int(p["sessionId"]))
                ok = rep is not None
                if ok:
                    await conn.send(P.envelope(P.STUDY_REPORT, rep))
            else:
                await conn.send(P.error("Operazione non valida", "bad_request", "study"))
                return
        except (KeyError, TypeError, ValueError):
            await conn.send(P.error("Dati non validi o percorso non trovato", "bad_request", "study"))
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

    async def on_contacts(self, conn: Connection, env: dict) -> None:
        """Risposta a una ricerca in rubrica, oppure i compleanni (clear=true: rubrica spenta)."""
        if self.contacts is None:
            return
        p, uid = env.get("payload") or {}, conn.user.id
        if env["type"] == P.CONTACTS_RESULT:
            self.contacts.resolve(uid, p)
            return
        if p.get("clear"):
            await self.contacts.clear(uid)
            log.info("Compleanni della rubrica di %s cancellati su richiesta", uid)
        elif isinstance(p.get("birthdays"), list):
            n = await self.contacts.save_birthdays(uid, [b for b in p["birthdays"] if isinstance(b, dict)])
            log.info("Rubrica %s: %d compleanni", uid, n)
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
            elif op in ("part_delete", "step_delete", "note_delete", "drawing_delete", "cad_delete", "pcb_delete"):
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
        self._spawn(self.restore_cards(conn))
        dc = getattr(self, "device_control", None)
        if dc is not None and not str(conn.device).startswith("desktop"):
            async def plan():   # «silenzioso durante gli impegni» e luoghi: il telefono riceve gli elenchi aggiornati
                try:
                    if (await self.store.settings(conn.user.id)).get("dnd_meetings"):
                        await dc.push_dnd_plan(conn.user.id, force=True)
                    places = getattr(self, "places", None)
                    if places is not None and await places.list(conn.user.id):
                        await places.sync_phone(conn.user.id)
                except Exception:  # noqa: BLE001
                    log.exception("Piano del silenzioso o luoghi non inviati")
            self._spawn(plan())

    async def restore_cards(self, conn: Connection) -> int:
        """L'app si è collegata: le rimandiamo le card ancora da decidere (in coda nell'app, una dopo l'altra).
        Le lezioni della revisione ancora «proposte» che hanno perso la card (riavvio del server) la ritrovano."""
        uid = conn.user.id
        if self.actions is None:
            return 0
        try:
            if self.review is not None and (not self.review.admins or uid in self.review.admins):
                refs = {a.ref for a in self.actions.open_for(uid)}
                missing = [le for le in await self.review.lessons("proposed") if f"lesson:{le['id']}" not in refs]
                if missing:
                    from .review import propose_lesson
                    fam, _, _ = uid.partition("_")
                    turn = Turn(user_id=uid, profile={}, default_city=self.s.default_city, tz=self.s.timezone,
                                household=fam, user_text="")
                    token = current_turn.set(turn)
                    try:
                        for le in missing[:10]:
                            await propose_lesson(le)
                    finally:
                        current_turn.reset(token)
            cards = self.actions.open_for(uid)
            for a in cards:
                await conn.send(P.envelope(P.ACTION_PROPOSAL, a.to_payload()))
            return len(cards)
        except Exception:  # noqa: BLE001 — le card restano comunque approvabili dalle Impostazioni
            log.exception("Card in sospeso non rimandate a %s", uid)
            return 0

    async def on_device(self, uid: str, t: str, payload: dict) -> None:
        """Esito di un comando al telefono (device_control.py) o impostazioni del telefono. Arriva dal WebSocket o
        da POST /device/event (app chiusa, svegliata da Firebase)."""
        if t == P.APP_NOTIFICATION:
            an = getattr(self, "app_notifications", None)
            if an is not None and isinstance(payload, dict):
                try:
                    res = await an.handle(uid, payload)
                    log.info("Notifica di un'app (%s) da %s: %s", payload.get("kind"), uid, res)
                except Exception:  # noqa: BLE001
                    log.exception("Notifica di un'app non gestita")
            return
        if t == P.PLACE_EVENT:
            places = getattr(self, "places", None)
            if places is not None and isinstance(payload, dict):
                await places.event(uid, payload)
            return
        dc = getattr(self, "device_control", None)
        if dc is None:
            return
        if t == P.DEVICE_RESULT:
            dc.resolve(uid, payload)
        elif t == P.DEVICE_SETTINGS:
            await dc.on_settings(uid, payload)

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
                if self.autonomy is not None:   # registro: anche le azioni confermate, con l'annullamento
                    lid = await self.autonomy.record(conn.user.id, act.kind, act.title, act.summary, "confermata",
                                                     result)
                    result = {**result, "logId": lid, "canUndo": bool(result.get("undo"))}
            else:
                act = await self.actions.cancel(pid, conn.user.id)
                result = {"status": "cancelled", "message": "Annullato" + (
                    ": la bozza resta in Gmail" if act.kind == "email.send" else "")}
        except ConsentError as e:
            result = {"status": "failed", "message": str(e)}
        await self.hub.reply(conn, P.envelope(P.ACTION_RESULT, {"proposalId": pid, **{
            k: v for k, v in result.items() if k != "undo"}}))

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
        """Chiamata dalla pagina di ritorno OAuth: avvisa i telefoni dell'utente e, se ora Alfred può leggere Drive,
        legge subito la Biblioteca (drive_docs.py) invece di aspettare il prossimo giro."""
        await self.hub.broadcast(user_id, P.envelope(P.GOOGLE_STATUS, await self.google.auth.status(user_id)))
        docs = getattr(self, "drive_docs", None)
        if docs is not None:
            async def first_sync():
                try:
                    if await docs.can_read(user_id):
                        await docs.sync_user(user_id)
                except Exception:  # noqa: BLE001
                    log.exception("Prima lettura della Biblioteca non riuscita")
            self._spawn(first_sync())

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

    # ------------------------------------------------------------------ aggiornamento dell'app Android
    app_updates = None

    async def announce_app_update(self, rel) -> None:
        """Versione nuova dell'APK: alle app collegate subito, ai telefoni con una push di soli dati (sveglia l'app
        anche chiusa, senza notifica: la notifica la mostra l'app se serve un tocco per installare)."""
        payload = rel.to_dict()
        for uid, conns in list(self.hub.conns.items()):
            for c in list(conns):
                await c.send(P.envelope(P.APP_UPDATE, payload))
        if self.fcm is None:
            return
        for uid in await self.store.user_ids():
            for d in await self.store.devices(uid):
                res = await self.fcm.send(d["token"], {"type": "app.update", "versionCode": str(rel.version_code),
                                                       "versionName": rel.version_name})
                if res == "unregistered":
                    await self.store.remove_device(d["token"])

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

    async def push_income(self, uid: str) -> None:
        """Seconda entrata aggiornata nell'app (sezione Business)."""
        if self.income is not None:
            await self.hub.broadcast(uid, P.envelope(P.INCOME_DATA, await self.income.app_data(uid)))

    async def push_leads(self, uid: str) -> None:
        """Sezione Clienti aggiornata su tutti i dispositivi dell'utente."""
        if self.leads is None:
            return
        from .leads import app_item
        items = [app_item(x) for x in await self.leads.store.list(uid)]
        await self.hub.broadcast(uid, P.envelope(P.LEADS_LIST, {"leads": items}))

    async def on_leads(self, conn: Connection, env: dict) -> None:
        """Sezione Clienti: elenco; cambio di stato, «non contattare», elimina."""
        if self.leads is None:
            await conn.send(P.envelope(P.LEADS_LIST, {"leads": []}))
            return
        from .leads import STATUSES, app_item
        uid, p = conn.user.id, env.get("payload") or {}
        if env["type"] == P.LEADS_UPDATE:
            try:
                lid = int(p["id"])
            except (KeyError, TypeError, ValueError):
                await conn.send(P.error("Dati non validi", "bad_request", "leads"))
                return
            op = p.get("op")
            if op == "status" and p.get("status") in STATUSES:
                await self.leads.store.update(uid, lid, p["status"], channel=p.get("channel"))
            elif op == "block":
                await self.leads.store.block(uid, lid, "dall'app")
            elif op == "delete":
                await self.leads.store.delete(uid, lid)
            else:
                await conn.send(P.error("Operazione non valida", "bad_request", "leads"))
                return
            await self.push_leads(uid)
            return
        items = [app_item(x) for x in await self.leads.store.list(uid)]
        await conn.send(P.envelope(P.LEADS_LIST, {"leads": items}))

    async def push_threads(self, uid: str) -> None:
        """Card «Riprendi» aggiornata su tutti i dispositivi dell'utente."""
        if self.threads is None:
            return
        from .threads import app_item
        items = [app_item(t) for t in await self.threads.open(uid, limit=10)]
        await self.hub.broadcast(uid, P.envelope(P.THREADS_LIST, {"threads": items}))

    async def on_threads(self, conn: Connection, env: dict) -> None:
        """Card «Riprendi»: elenco dei fili aperti; «Fatto» o «Non mi interessa» li chiudono."""
        if self.threads is None:
            await conn.send(P.envelope(P.THREADS_LIST, {"threads": []}))
            return
        from .threads import app_item
        uid, p = conn.user.id, env.get("payload") or {}
        if env["type"] == P.THREADS_UPDATE:
            try:
                tid = int(p["id"])
            except (KeyError, TypeError, ValueError):
                await conn.send(P.error("Dati non validi", "bad_request", "threads"))
                return
            await self.threads.close(uid, tid, "dismissed" if p.get("op") == "dismiss" else "done")
            await self.push_threads(uid)
            return
        items = [app_item(t) for t in await self.threads.open(uid, limit=10)]
        await conn.send(P.envelope(P.THREADS_LIST, {"threads": items}))

    async def on_business(self, conn: Connection, env: dict) -> None:
        """Sezione Business dell'app: elenco, piano completo, elimina, salva su Drive (business_plans.py)."""
        if self.business_plans is None:
            await conn.send(P.error("Piani di business non disponibili", "unavailable", "business"))
            return
        from .business_plans import BusinessPlans
        uid, t, p = conn.user.id, env["type"], env.get("payload") or {}

        async def send_list():
            items = [BusinessPlans.app_item(x) for x in await self.business_plans.list(uid)]
            await self.hub.broadcast(uid, P.envelope(P.BUSINESS_LIST, {"plans": items}))

        if t == P.BUSINESS_REQUEST:
            items = [BusinessPlans.app_item(x) for x in await self.business_plans.list(uid)]
            await conn.send(P.envelope(P.BUSINESS_LIST, {"plans": items}))
            return
        try:
            pid = int(p["id"])
        except (KeyError, TypeError, ValueError):
            await conn.send(P.error("Dati non validi", "bad_request", "business"))
            return
        r = await self.business_plans.get(uid, pid)
        if r is None:
            await conn.send(P.error("Piano non trovato", "not_found", "business"))
            return
        if t == P.BUSINESS_GET:
            await conn.send(P.envelope(P.BUSINESS_ITEM, BusinessPlans.app_item(r, full=True)))
        elif p.get("op") == "delete":           # l'app ha già chiesto conferma
            await self.business_plans.delete(uid, pid)
            await send_list()
        elif p.get("op") == "drive":
            msg = await self.business_to_drive(uid, r)
            await conn.send(P.envelope(P.CHAT_REPLY, {"text": msg, "agent": "Business", "notify": False}))
            await send_list()
        else:
            await conn.send(P.error("Operazione non valida", "bad_request", "business"))

    async def business_to_drive(self, uid: str, r: dict) -> str:
        """PDF del piano in Drive › Alfred › Business (permesso drive.file: solo file creati da Alfred)."""
        google = getattr(self, "google", None)
        if google is None or not getattr(google, "enabled", False):
            return "Google non è collegato: collegalo nelle Impostazioni per salvare su Drive."
        import tempfile
        from pathlib import Path

        from .business_pdf import build, file_name
        try:
            drive = google.drive
            root = await drive.find_folder(uid, "Alfred") or await drive.create_folder(uid, "Alfred")
            folder = await drive.find_folder(uid, "Business", root) or await drive.create_folder(uid, "Business", root)
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / file_name(r)
                path.write_bytes(build(r))
                res = await drive.upload(uid, path, folder, "application/pdf")
            await self.business_plans.set_drive(uid, r["id"], res.get("id", ""))
            return f"Salvato su Drive in Alfred › Business: {path.name}"
        except Exception as e:  # noqa: BLE001
            log.exception("Piano non salvato su Drive")
            return f"Non sono riuscito a salvarlo su Drive ({type(e).__name__}). Riprova o ricollega Google."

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

    async def deliver_discovery(self, uid: str, run: dict, text: str) -> None:
        """Missione di scoperta finita: notifica, messaggio in chat e in cronologia (per poterne parlare)."""
        from langchain_core.messages import AIMessage
        title = "🧪 Scoperta conclusa" if run.get("status") == "done" else "🧪 Scoperta interrotta"
        pushed = await self.push(uid, title, text.split("\n")[1] if "\n" in text else text, tag="discovery")
        env = P.envelope(P.CHAT_REPLY, {"text": text, "agent": "Laboratorio", "pushed": pushed, "notify": True})
        await self.hub.broadcast(uid, env)
        try:
            await self.graph.aupdate_state({"configurable": {"thread_id": uid}},
                                           {"messages": [AIMessage(content=text + "\n\n" + (run.get("report") or "")[:5000],
                                                                   name="officina", id=env["id"],
                                                                   additional_kwargs={"ts": env["ts"]})]},
                                           as_node="finish")
        except Exception:  # noqa: BLE001
            log.exception("Scoperta non salvata nella cronologia")

    # ------------------------------------------------------------------ autonomia
    async def _autonomy_env(self, uid: str) -> dict:
        d = await self.autonomy.data(uid) if self.autonomy is not None else {"rules": [], "log": []}
        if self.triggers is not None:
            d["triggers"] = await self.triggers.list(uid)
            d["triggerLog"] = await self.triggers.recent(uid)
        if self.routine is not None:
            d["routines"] = await self.routine.data(uid)
        if self.review is not None and (not self.review.admins or uid in self.review.admins):
            d["lessons"] = [x for x in await self.review.lessons() if x["status"] in ("proposed", "approved")]
            d["review"] = await self.review.last()
        return P.envelope(P.AUTONOMY_DATA, d)

    async def on_autonomy(self, conn: Connection, env: dict) -> None:
        uid, t, p = conn.user.id, env["type"], env.get("payload") or {}
        msg, ok = None, True
        try:
            if t == P.AUTONOMY_UNDO and self.autonomy is not None:
                msg = await self.autonomy.undo(uid, int(p["logId"]))
                if self.overview is not None:
                    self.overview.invalidate(uid)
            elif t == P.AUTONOMY_RULE and self.autonomy is not None:
                rid = int(p["id"])
                ok = await (self.autonomy.revoke(uid, rid) if p.get("delete") else
                            self.autonomy.set_enabled(uid, rid, bool(p.get("enabled"))))
                msg = "Autorizzazione aggiornata" if ok else "Autorizzazione non trovata"
            elif t == P.ROUTINE_UPDATE and self.routine is not None:
                on = bool(p.get("on"))
                await self.store.update_settings(uid, {"routine_suggest": on})
                if not on:
                    await self.routine.forget(uid)
                msg = "Proposte dalle abitudini accese" if on else "Proposte dalle abitudini spente (annotazioni cancellate)"
            elif t == P.TRIGGER_UPDATE and self.triggers is not None:
                tid = int(p["id"])
                ok = await (self.triggers.delete(uid, tid) if p.get("delete") else
                            self.triggers.set_enabled(uid, tid, bool(p.get("enabled"))))
                msg = "Regola aggiornata" if ok else "Regola non trovata"
            elif t == P.LESSON_UPDATE and self.review is not None:
                if self.review.admins and uid not in self.review.admins:
                    ok, msg = False, "Riservato agli amministratori"
                elif p.get("action") == "forget":
                    ok = await self.review.forget(int(p["id"]))
                    msg = "Lezione tolta" if ok else "Lezione non trovata"
                else:
                    approve = p.get("action") == "approve"
                    ok = await self.review.decide(int(p["id"]), approve)
                    msg = (("Lezione attiva" if approve else "Lezione scartata") if ok
                           else "Lezione non trovata o già decisa")
                    # decisa dalle Impostazioni: la sua card sparisce anche dalle altre schermate
                    for pid in (self.actions.drop_ref(uid, f"lesson:{int(p['id'])}") if self.actions else []):
                        await self.hub.broadcast(uid, P.envelope(P.ACTION_RESULT, {
                            "proposalId": pid, "status": "cancelled", "message": msg}))
        except (KeyError, TypeError, ValueError):
            await conn.send(P.error("Dati non validi", "bad_request", t))
            return
        if msg is not None:
            await conn.send(P.envelope(P.AUTONOMY_RESULT, {"ok": ok, "message": msg}))
        await conn.send(await self._autonomy_env(uid))

    async def mail_alert(self, uid: str, data: dict, habits=None) -> bool:
        """Email nuova: se è davvero importante (preventivo, fattura, contratto… con allegato o da un mittente che
        leggi sempre) avvisa subito, di giorno. Di notte resta per il briefing del mattino."""
        if self.google is None or not getattr(self.google, "enabled", False):
            return False
        from . import mail_triage as mt
        from .mail_habits import sender_email
        habit = "normale"
        if habits is not None:
            habit = (await habits.kinds(uid)).get(sender_email(data.get("from")), "normale")
        d = await mt.digest(self.google.gmail, uid, data["id"], habit)
        if d["triage"].score < mt.ALERT:
            return False
        hour = datetime.now(ZoneInfo(await self.store.timezone(uid, self.s.timezone))).hour
        if not 7 <= hour < 22:
            return False
        what = d["triage"].category or "email importante"
        text = f"{d['from']}: {d['subject']}"
        if d.get("attachment_name"):
            text += f" — allegato «{d['attachment_name']}»"
        # per l'iniziativa: se tra qualche giorno non risulta una risposta, Alfred propone una bozza (proactive.py)
        from .mail_habits import sender_name
        await self.store.log_event(uid, "mail.important", {"id": data["id"], "from": sender_email(data.get("from")),
                                                            "name": data.get("name") or sender_name(d["from"]),
                                                            "subject": d["subject"][:200]})
        text += f"\nChieda «riassumimi l'email di {d['from'].split('<')[0].strip() or d['from']}» per i dettagli."
        await self.notify_user(uid, f"📎 {what.capitalize()} in arrivo", text, tag="mail")
        return True

    async def notify_user(self, uid: str, title: str, text: str, tag: str = "trigger") -> None:
        """Avviso nato da una regola: push + messaggio in chat (in coda se il telefono è scollegato)."""
        pushed = await self.push(uid, title, text[:180], tag=tag)
        env = P.envelope(P.CHAT_REPLY, {"text": f"**{title}**\n{text}", "agent": "Alfred", "pushed": pushed,
                                         "notify": True})
        await self.hub.broadcast(uid, env)

    async def notify_rule(self, rule: dict, title: str, text: str) -> None:
        """Avviso di una regola «quando… allora…»: push + chat con «Non serve più», e nella CRONOLOGIA con il numero
        della regola. Così «questo promemoria è sbagliato» / «era solo per ieri» si collega alla regola giusta."""
        from langchain_core.messages import AIMessage
        uid = rule["userId"]
        pushed = await self.push(uid, title, text[:180], tag="trigger")
        once = bool(rule.get("cond", {}).get("once"))
        payload: dict = {"text": f"**{title}**\n{text}", "agent": "Alfred", "pushed": pushed, "notify": True}
        if not once:   # una regola «una volta sola» si è già chiusa: niente da togliere
            payload["suggestion"] = {"id": f"trigger-{rule['id']}", "rule": "trigger_drop",
                                     "accept": f"Elimina la regola n° {rule['id']} «{rule['name']}»: non serve più",
                                     "acceptLabel": "Non serve più"}
        env = P.envelope(P.CHAT_REPLY, payload)
        await self.hub.broadcast(uid, env)
        note = " Era una volta sola: ora è chiusa." if once else ""
        try:
            await self.graph.aupdate_state(
                {"configurable": {"thread_id": uid}},
                {"messages": [AIMessage(content=f"[Avviso della regola n° {rule['id']} «{rule['name']}»] {text}{note}",
                                        name=self.registry.orchestrator_name, id=env["id"],
                                        additional_kwargs={"ts": env["ts"]})]},
                as_node="finish")
        except Exception:  # noqa: BLE001
            log.exception("Avviso della regola non salvato nella cronologia")

    async def run_trigger(self, rule: dict, instruction: str, data: dict) -> str:
        """Regola «quando… allora…» con azione 'ask': Alfred lavora in background come se l'utente gli avesse
        scritto. Le azioni che escono chiedono conferma (turn.from_trigger), salvo autorizzazioni per le regole."""
        from .auth import User
        from .triggers import event_text
        user = User(family_id=rule["familyId"], member_id=rule["memberId"])
        conn = _BackgroundConn(user)
        text = (f"[Regola automatica n° {rule['id']} «{rule['name']}», partita da sola] {instruction}\n\n"
                + event_text(rule["event"], data))
        async with self.user_locks[user.id]:
            results, turn = await self._run_turn(conn, text, None, voice=False, from_trigger=True)
            await self._save_traces(user.id, text, results)
            await self._deliver(conn, results, turn, None)
        reply = next((r["message"] for r in results if r.get("message")), "")
        await self.push(user.id, "⚡ " + rule["name"], (reply or "Fatto")[:180], tag="trigger")
        bits = [f"{len(turn.proposals)} da confermare"] if turn.proposals else []
        bits += [f"{len(turn.auto_actions)} fatte da sole"] if turn.auto_actions else []
        return "eseguita" + (f" ({', '.join(bits)})" if bits else "")

    async def run_initiative(self, uid: str, title: str, instruction: str) -> dict:
        """Iniziativa autorizzata (proactive.act): Alfred lavora in background come se l'utente avesse detto sì,
        poi lo dice in chat («Ho preso l'iniziativa…») e con una push. Le azioni verso l'esterno chiedono conferma
        (from_trigger), salvo autorizzazioni valide anche per le regole."""
        from .auth import User
        fam, _, member = uid.partition("_")
        conn = _BackgroundConn(User(family_id=fam, member_id=member))
        text = f"[Iniziativa di Alfred, autorizzata dall'utente: «{title}»] {instruction}"
        try:
            async with self.user_locks[uid]:
                results, turn = await self._run_turn(conn, text, None, voice=False, from_trigger=True)
                for r in results:
                    if r.get("message"):
                        r["message"] = f"**Ho preso l'iniziativa: {title}**\n{r['message']}"
                await self._save_traces(uid, text, results)
                await self._deliver(conn, results, turn, None)
        except Exception as e:  # noqa: BLE001
            log.exception("Iniziativa non riuscita per %s", uid)
            await self.notify_user(uid, f"Iniziativa non riuscita: {title}",
                                   "Volevo farlo da solo ma qualcosa è andato storto: me lo chieda quando vuole.",
                                   tag="proactive")
            return {"error": type(e).__name__}
        reply = next((r["message"] for r in results if r.get("message")), "")
        await self.push(uid, "✓ " + title, reply.split("\n", 1)[-1][:180], tag="proactive")
        return {"reply": reply.split("\n", 1)[-1]}

    # ------------------------------------------------------------------ ingaggio di un esperto (delegate.py)
    async def delegate(self, uid: str, expert: str, task: str, user_text: str) -> None:
        """Avvia un esperto in background per conto di Alfred; la risposta arriva in chat (e come push)."""
        self._spawn(self._run_delegated(uid, expert, task, user_text))
        self._spawn(self._learn_route(user_text, expert))

    async def _run_delegated(self, uid: str, expert: str, task: str, user_text: str) -> None:
        from langchain_core.messages import AIMessage

        from .auth import User
        from .graph import run_assignment
        fam, _, member = uid.partition("_")
        conn = _BackgroundConn(User(family_id=fam, member_id=member))
        label = self.registry.label(expert)
        config = {"configurable": {"thread_id": uid}}
        # stesso lucchetto dei messaggi: parte quando il turno che l'ha ingaggiato è finito, così la cronologia
        # contiene già la domanda e il «ho ingaggiato…» di Alfred
        async with self.user_locks[uid]:
            for c in list(self.hub.conns.get(uid, ())):
                await c.send(P.envelope(P.CHAT_TYPING, {"typing": True, "agent": label}))
            try:
                snap = await self.graph.aget_state(config)
                history = list((snap.values or {}).get("messages") or []) if snap else []
                # l'esperto riparte dall'ultima domanda dell'utente (non dal «ho ingaggiato…» di Alfred)
                cut = max((i for i, m in enumerate(history) if isinstance(m, HumanMessage)), default=-1)
                history = history[:cut + 1] if cut >= 0 else [HumanMessage(content=user_text or task)]
                profile = await self.store.profile(uid)
                ctx, domain_ctx = await self._context(uid, profile, user_text or task, False)
                turn = Turn(user_id=uid, profile=profile, default_city=self.s.default_city,
                            tz=await self.store.timezone(uid, self.s.timezone),
                            location=(await self.store.settings(uid)).get("location"), household=fam,
                            user_text=user_text or task)
                token = current_turn.set(turn)
                try:
                    res = await run_assignment(self.brain, self.registry, {"expert": expert, "task": task}, history,
                                               ctx, domain_ctx, getattr(self.s, "delegate_timeout", 300))
                finally:
                    current_turn.reset(token)
                if not res.get("message"):
                    res["message"] = f"{label} non ha trovato niente da dire su questa richiesta."
                ts = int(time.time() * 1000)
                await self.graph.aupdate_state(config, {"messages": [AIMessage(
                    content=res["message"], name=expert, id=res["id"], additional_kwargs={"ts": ts})]},
                    as_node="finish")
                await self._save_traces(uid, user_text or task, [res])
                await self._deliver(conn, [res], turn, None)
                ok = not res.get("error")
            except Exception:
                log.exception("Ingaggio di %s fallito per %s", expert, uid)
                await self.hub.reply(conn, P.envelope(P.CHAT_REPLY, {
                    "text": f"{label} non è riuscito a completare la richiesta che gli avevo affidato. "
                            "Riprovi tra poco, oppure gliela chieda direttamente.", "agent": label}))
                res, ok = {"message": f"{label}: richiesta non completata"}, False
            finally:
                for c in list(self.hub.conns.get(uid, ())):
                    await c.send(P.envelope(P.CHAT_TYPING, {"typing": False}))
        log.info("Ingaggio di %s per %s %s", expert, uid, "completato" if ok else "con errore")
        if not self.hub.conns.get(uid):     # nessuna app aperta: la notifica
            try:
                await self.push(uid, f"{label} ha risposto", (res.get("message") or "")[:180], tag="delegate")
            except Exception:  # noqa: BLE001
                log.exception("Push dell'ingaggio non inviata")

    # ------------------------------------------------------------------ obiettivi lunghi (goals.py)
    goals = None
    goal_runner = None

    async def run_goal_step(self, uid: str, g: dict, step: dict) -> dict:
        """Un passo di un obiettivo: l'esperto lavora in background (senza bloccare la chat), poi il risultato
        va in chat e in cronologia (si può rispondere: «sì, manda la mail»)."""
        from langchain_core.messages import AIMessage

        from .auth import User
        from .goals import step_task, take_step_state
        from .graph import run_assignment
        from zoneinfo import ZoneInfo
        fam, _, member = uid.partition("_")
        conn = _BackgroundConn(User(family_id=fam, member_id=member))
        expert = step["expert"]
        tz = await self.store.timezone(uid, self.s.timezone)
        task = step_task(g, step, ZoneInfo(tz))
        profile = await self.store.profile(uid)
        ctx, domain_ctx = await self._context(uid, profile, f"{g['title']}: {step['title']}", False)
        # from_trigger: le azioni verso l'esterno chiedono conferma, salvo autorizzazioni valide anche per le regole
        turn = Turn(user_id=uid, profile=profile, default_city=self.s.default_city, tz=tz,
                    location=(await self.store.settings(uid)).get("location"), household=fam,
                    user_text=f"[obiettivo] {g['title']}: {step['title']}", from_trigger=True,
                    goal={"goal_id": g["id"], "step_id": step["id"]})
        token = current_turn.set(turn)
        try:
            res = await run_assignment(self.brain, self.registry, {"expert": expert, "task": task},
                                       [HumanMessage(content=task)], ctx, domain_ctx,
                                       getattr(self.s, "delegate_timeout", 300))
        finally:
            current_turn.reset(token)
        res["goal_state"] = take_step_state(step["id"])
        if res.get("error"):
            return res
        from .goals import NOTHING_NEW
        if step.get("repeatDays") and NOTHING_NEW.match(res.get("message") or ""):
            return res        # ricerca periodica senza novità: solo nel diario, niente chat né notifica
        label = self.registry.label(expert)
        head = f"🎯 {g['title']} · passo {step['idx'] + 1}: {step['title']}"
        res["message"] = f"**{head}**\n{res.get('message') or 'Fatto.'}"
        config = {"configurable": {"thread_id": uid}}
        async with self.user_locks[uid]:          # solo per scrivere in cronologia e consegnare
            await self.graph.aupdate_state(config, {"messages": [AIMessage(
                content=res["message"], name=expert, id=res["id"], additional_kwargs={"ts": int(time.time() * 1000)})]},
                as_node="finish")
            await self._deliver(conn, [res], turn, None)
        if not self.hub.conns.get(uid):
            try:
                await self.push(uid, f"🎯 {g['title']}", f"{label}: {step['title']}", tag="goal")
            except Exception:  # noqa: BLE001
                log.exception("Push dell'obiettivo non inviata")
        return res

    async def on_goals(self, conn: Connection, env: dict) -> None:
        uid, t, p = conn.user.id, env["type"], env.get("payload") or {}
        if self.goals is None:
            await conn.send(P.envelope(P.GOALS_DATA, {"goals": [], "enabled": False}))
            return
        msg = None
        try:
            if t == P.GOALS_ACTION:
                gid, action = int(p["id"]), str(p["action"])
                status = {"pause": "paused", "resume": "active", "cancel": "cancelled"}.get(action)
                if action == "complete":
                    ok = await self.goals.get(uid, gid) is not None
                    if ok:
                        await self.goals.complete(gid, "Segnato come raggiunto dall'utente")
                elif status:
                    ok = await self.goals.set_status(uid, gid, status, {"pause": "Messo in pausa dall'app",
                                                                        "resume": "Ripreso dall'app",
                                                                        "cancel": "Chiuso dall'app"}[action])
                else:
                    ok = False
                msg = "Obiettivo aggiornato" if ok else "Obiettivo non trovato"
        except (KeyError, TypeError, ValueError):
            await conn.send(P.error("Dati non validi", "bad_request", t))
            return
        await conn.send(P.envelope(P.GOALS_DATA, {"goals": await self.goals.list(uid), "enabled": True,
                                                  "message": msg}))

    async def _learn_route(self, text: str, expert: str) -> None:
        """Il router aveva saltato questo esperto: la frase diventa un esempio (subito per il confronto di
        significato, al prossimo addestramento per il router locale) e un caso per la revisione notturna."""
        if not text:
            return
        try:
            from pathlib import Path

            from .review import append_seeds
            append_seeds(Path(self.s.db_path).parent / "router_seed_learned.jsonl",
                         [{"text": text[:300], "experts": [expert]}])
            rl = getattr(self.brain, "route_log", None)
            if rl is not None:
                await rl.add(text, [expert], "correction", None, False)
        except Exception:  # noqa: BLE001 - imparare non deve mai bloccare
            log.exception("Esempio del router non salvato")

    async def keep_promise(self, uid: str, user_text: str, results: list[dict], turn: Turn) -> str | None:
        """Rete di sicurezza: Alfred ha promesso una risposta ("tra poco arriva", "sta controllando") senza
        ingaggiare nessuno. Se si capisce quale esperto (nominato nella risposta o dalle parole della domanda),
        lo si ingaggia davvero. Ritorna il nome dell'esperto ingaggiato."""
        if turn.delegations or any(r.get("name") != self.registry.orchestrator_name for r in results):
            return None
        reply = "\n".join(r.get("message") or "" for r in results)
        if not _PROMISE.search(reply) or re.search(r"\bricerc", reply, re.I):
            return None
        experts = self.registry.experts
        # prima le parole della domanda, poi il significato, infine l'esperto nominato nella risposta ("DevOps")
        from .routing_cues import matches
        named = matches(user_text, set(experts))
        if not named and getattr(self.brain, "semantic", None) is not None:
            m = await self.brain.semantic.match(user_text)
            named = m.experts if m else []
        if not named:
            named = [n for n, sk in experts.items() if re.search(r"\b" + re.escape(sk.label) + r"\b", reply)]
        if not named:
            log.warning("Alfred ha promesso una risposta senza ingaggiare nessuno e non so chi: «%s»", reply[:120])
            return None
        name = named[0]
        log.warning("Alfred ha promesso una risposta senza ingaggiare: ingaggio %s automaticamente", name)
        turn.delegations.append(name)
        await self.delegate(uid, name, user_text, user_text)
        return name

    async def review_deliver(self, uid: str, text: str) -> None:
        await self.notify_user(uid, "🌙 Revisione notturna", text.split("\n", 1)[1] if "\n" in text else text,
                               tag="review")

    async def review_propose(self, uid: str, lesson: dict) -> None:
        """Card per approvare una lezione della revisione notturna, fuori da un turno di chat (valida 24 ore)."""
        from .auth import User
        from .review import propose_lesson
        fam, _, member = uid.partition("_")
        turn = Turn(user_id=uid, profile={}, default_city=self.s.default_city, tz=self.s.timezone, household=fam,
                    user_text="")
        token = current_turn.set(turn)
        try:
            await propose_lesson(lesson)
        finally:
            current_turn.reset(token)
        conn = _BackgroundConn(User(family_id=fam, member_id=member))
        for env in turn.proposals:
            await self.hub.reply(conn, env)

    async def usage_report(self, uid: str, days: int = 30, only_me: bool = False) -> dict:
        from .usage import METER
        r = await METER.report(max(1, min(int(days or 30), 365)), uid if only_me else None)
        labels = {n: s.label for n, s in self.registry.skills.items()}
        labels.update({"smistamento": "Smistamento e memoria", "formattazione": "Formattazione dei piani",
                       "scoperta": "Laboratorio di scoperta", "altro": "Ricerche e altro",
                       self.registry.orchestrator_name: "Alfred (chat)"})
        for a in r.get("byAgent", []):
            a["label"] = labels.get(a["agent"], a["agent"])
        return r

    async def on_usage(self, conn: Connection, env: dict) -> None:
        p = env.get("payload") or {}
        r = await self.usage_report(conn.user.id, p.get("days") or 30, bool(p.get("onlyMe")))
        await conn.send(P.envelope(P.USAGE_DATA, r))

    async def cad_progress(self, uid: str, payload: dict) -> None:
        await self.hub.broadcast(uid, P.envelope(P.CAD_PROGRESS, payload))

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
            if mine and "\n\n[Foto allegata dall'utente." in text:   # nella chat si vede la domanda, non la descrizione
                text = text.split("\n\n[Foto allegata dall'utente.", 1)[0] + "\n📷 Foto"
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
        corr = getattr(self, "food_corrections", None)
        if env.get("type") == P.FOOD_CORRECTION:
            p = env.get("payload") or {}
            if corr is not None and await corr.add(conn.user.id, p.get("wrong", ""), p.get("right", "")):
                log.info("Cibo: correzione «%s» → «%s»", p.get("wrong"), p.get("right"))
            return
        if self.food is None:
            await self.hub.reply(conn, P.error("Analisi delle foto non attiva sul server", "unavailable", "food"))
            return
        if corr is not None and isinstance(env.get("payload"), dict):
            env["payload"]["learned"] = await corr.recent(conn.user.id)
        reply = await handle_food_analyze(env, self.food)
        await self.hub.reply(conn, reply)

    async def on_bodyscan(self, conn: Connection, env: dict) -> None:
        """Scansione del corpo: foto + misure → numeri, obiettivi e avatar; storico per i confronti."""
        import asyncio as _aio
        from .body import scan as bs
        from .body.assess import Measures
        uid, t, p = conn.user.id, env["type"], env.get("payload") or {}
        store = self.bodyscans
        if store is None:
            await self.hub.reply(conn, P.error("Scansione del corpo non attiva", "unavailable", "bodyscan"))
            return
        if t == P.BODYSCAN_DELETE:
            n = await store.delete(uid, int(p["id"]) if p.get("id") is not None else None)
            log.info("Scansioni del corpo cancellate per %s: %d", uid, n)
        if t in (P.BODYSCAN_LIST, P.BODYSCAN_DELETE):
            await conn.send(P.envelope(P.BODYSCAN_DATA, {"scans": _scan_list(await store.list(uid))}))
            return
        try:
            m = Measures(sex=str(p.get("sex") or "").lower()[:1], age=int(p.get("age") or 0),
                         height_cm=float(p.get("heightCm") or 0), weight_kg=float(p.get("weightKg") or 0),
                         waist_cm=_f(p.get("waistCm")), neck_cm=_f(p.get("neckCm")), hip_cm=_f(p.get("hipCm")),
                         activity=str(p.get("activity") or "moderato"), goal=str(p.get("goal") or "ricomposizione"),
                         training_years=float(p.get("trainingYears") or 0), bia_bf=_f(p.get("biaBf")))
            problems = m.check()
            if problems:
                raise ValueError("; ".join(problems))
            photos, images = {}, []
            for key in ("front", "side"):
                if p.get(key):
                    data, b64 = await _aio.to_thread(bs.shrink_jpeg, p[key])
                    photos[f"foto_{'fronte' if key == 'front' else 'lato'}.jpg"] = data
                    images.append((b64, "image/jpeg"))
            # scansione 3D dal video a 360°: GPU se configurata, altrimenti CPU del server
            recon = None
            frames_b64 = [f for f in (p.get("frames") or []) if isinstance(f, str)][:48]
            if frames_b64:
                recon = await self._reconstruct_body(frames_b64, m.height_cm)
                if not images:                      # foto per la visione: il primo fotogramma e uno di lato
                    n = recon["info"].get("fotogrammi_del_giro") or len(frames_b64)
                    for name, idx in (("foto_fronte.jpg", 0), ("foto_lato.jpg", max(1, n // 4))):
                        data, b64 = await _aio.to_thread(bs.shrink_jpeg, frames_b64[min(idx, len(frames_b64) - 1)])
                        photos[name] = data
                        images.append((b64, "image/jpeg"))
            vision = None
            if images and self.body_vision is not None:
                vision = await self.body_vision(images)
            previous = await store.latest(uid)
            res, files = await _aio.to_thread(bs.run_scan, m, vision, previous)
            if recon is not None:
                files.update(await _aio.to_thread(bs.real_avatar_files, recon, res))
            files.update(photos)
            measures = {k: v for k, v in m.__dict__.items() if k not in ("notes", "visual_bf")}
            sid = await store.add(uid, measures, vision, res, files)
            # il profilo si aggiorna con peso e altezza (e il sesso, se mancava)
            await self.store.update_profile(uid, {"weight_kg": m.weight_kg, "height_cm": int(round(m.height_cm))})
            text = bs.summary(res, vision)
            scan = _scan_list([s for s in await store.list(uid, 1)])[0]
            await self.hub.reply(conn, P.envelope(P.BODYSCAN_RESULT, {"scan": scan, "text": text,
                                                                        "replyTo": env.get("id")}))
            log.info("Scansione del corpo %s per %s", sid, uid)
        except (ValueError, TypeError) as e:
            await self.hub.reply(conn, P.error(str(e) if p.get("frames") else f"Dati non validi: {e}", "invalid",
                                               "bodyscan"))
        except Exception:
            log.exception("Scansione del corpo fallita")
            await self.hub.reply(conn, P.error("Scansione non riuscita, riprova", "failed", "bodyscan"))

    async def _reconstruct_body(self, frames_b64: list[str], height_cm: float) -> dict:
        import asyncio as _aio
        from .body import capture
        s = self.s
        if s.body_gpu_url and s.body_gpu_token:
            from .body.gpu import remote_reconstruct
            recon = await remote_reconstruct(s.body_gpu_url, s.body_gpu_token, frames_b64, height_cm,
                                             timeout=s.body_gpu_timeout)
            if recon is not None:
                return recon
        frames = await _aio.to_thread(capture.decode_frames, frames_b64)
        recon = await _aio.to_thread(capture.reconstruct, frames, height_cm)
        recon["info"]["motore"] = "cpu"
        return recon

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
