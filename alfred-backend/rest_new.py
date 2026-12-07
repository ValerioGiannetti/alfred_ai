"""Server di Alfred: FastAPI + WebSocket nel protocollo dell'app.

Avvio:
    uvicorn rest_new:app --host 0.0.0.0 --port 8088
L'app si collega a  wss://<host>/ws/agent  con header  Authorization: Bearer <token>.
"""
from __future__ import annotations

import logging
import os
from contextlib import AsyncExitStack, asynccontextmanager

from dotenv import load_dotenv

load_dotenv()

import html  # noqa: E402

import uvicorn  # noqa: E402
from fastapi import FastAPI, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import HTMLResponse  # noqa: E402
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver  # noqa: E402

from alfred_agents import protocol as P  # noqa: E402
from alfred_agents.auth import Authenticator  # noqa: E402
from model_profiles import describe  # noqa: E402
from alfred_agents.brain import GroqBrain  # noqa: E402
from alfred_agents.config import Settings  # noqa: E402
from alfred_agents.graph import build_graph  # noqa: E402
from alfred_agents.memory import make_memory  # noqa: E402
from alfred_agents.service import AlfredService, Connection  # noqa: E402
from alfred_agents.skills import SkillRegistry  # noqa: E402
from alfred_agents.store import Store  # noqa: E402
from alfred_agents.tools import build_tools  # noqa: E402

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("alfred")


def make_concierge(settings: Settings):
    from alfred_concierge import (BookingManager, ConciergeHandler, ConciergeService, HandoffProvider,
                                  RequestQueueProvider, make_extractor)

    async def booking_request(card, req, ref):
        # Qui un operatore (o un futuro agent) contatta il locale. Per ora resta nel log.
        log.info("Richiesta di prenotazione %s per %s: %s", ref, card["title"], req.summary_it(card["type"]))

    extractor = None
    if settings.concierge_extractor == "groq" and os.getenv("GROQ_API_KEY"):
        extractor = make_extractor("groq")
    elif settings.concierge_extractor == "anthropic" and os.getenv("ANTHROPIC_API_KEY"):
        extractor = make_extractor("anthropic")
    return ConciergeHandler(ConciergeService(extractor=extractor),
                            BookingManager([RequestQueueProvider(booking_request), HandoffProvider()]))


def make_food(settings: Settings):
    if not settings.vision_enabled:
        return None
    from alfred_food import FoodAnalyzer
    try:
        return FoodAnalyzer()
    except Exception:
        log.exception("Analisi foto disattivata")
        return None


@asynccontextmanager
async def build_services():
    """Crea e chiude tutti i servizi. Restituisce (Authenticator, AlfredService)."""
    settings = Settings()
    auth = Authenticator(settings.users, settings.dev_no_auth)
    if not auth.configured and not settings.dev_no_auth:
        log.error("Nessun utente in ALFRED_USERS: ogni connessione verrà rifiutata (vedi README)")
    if settings.dev_no_auth:
        log.warning("ALFRED_DEV_NO_AUTH attivo: connessioni senza token accettate. Solo per sviluppo!")
    async with AsyncExitStack() as stack:
        store = await Store(settings.db_path).open()
        stack.push_async_callback(store.close)
        saver = await stack.enter_async_context(AsyncSqliteSaver.from_conn_string(settings.checkpoint_db))
        memory = await make_memory(settings)
        registry = SkillRegistry(settings.skills_dir)
        concierge = make_concierge(settings)
        stack.push_async_callback(concierge.service.aclose)
        food = make_food(settings)
        if food is not None:
            stack.push_async_callback(food.aclose)
        recipes = None
        if os.getenv("SPOONACULAR_API_KEY"):
            from alfred_agents.recipes import SpoonacularClient
            recipes = await SpoonacularClient().open()
            stack.push_async_callback(recipes.aclose)
            log.info("Ricette Spoonacular attive (%s punti/giorno)", recipes.cfg.daily_points)
        # Google (Agenda, Comunicazioni), azioni con consenso, meteo, briefing, notifiche push
        from alfred_agents.actions import ActionManager
        from alfred_agents.proactive import ProactiveEngine
        from alfred_agents.briefing import BriefingBuilder, BriefingScheduler
        from alfred_agents.fcm import FcmSender
        from alfred_agents.weather import Weather
        from alfred_google import GoogleAuth, GoogleConfig, GoogleService
        gcfg = GoogleConfig()
        google_auth = GoogleAuth(gcfg, store.db)
        await google_auth.setup()
        stack.push_async_callback(google_auth.aclose)
        google = GoogleService(google_auth)
        if not gcfg.enabled:
            log.warning("Google non configurato (mancano %s): Agenda e Comunicazioni senza dati", ", ".join(gcfg.missing()))
        actions = ActionManager()
        weather = Weather()
        stack.push_async_callback(weather.aclose)
        # Casa e vita quotidiana: spesa, dispensa e scadenze (condivise in famiglia) + finanze in sola lettura
        from alfred_agents.finance import FinanceClient
        from alfred_agents.household import Household
        household = Household(store.db)
        await household.setup()
        finance = FinanceClient()
        stack.push_async_callback(finance.aclose)
        if not finance.enabled:
            log.warning("FINANCE_API_URL non impostato: l'agent Finanze risponde che l'app non è collegata")
        from alfred_agents.transport import Flights, TrainStatus
        from alfred_agents.trips import Trips
        trips = Trips(store.db)
        await trips.setup()
        flights, trains = Flights(store=store), TrainStatus()
        from alfred_agents.products import Products
        products = Products(store=store)
        stack.push_async_callback(products.aclose)
        stack.push_async_callback(flights.aclose)
        stack.push_async_callback(trains.aclose)
        if not flights.enabled:
            log.warning("SERPAPI_API_KEY non impostata: niente ricerca voli (Viaggi dà solo il link a Google Flights)")
        from alfred_agents.devops import DevOps
        from alfred_agents.study import Study
        study = Study(store.db)
        await study.setup()
        from alfred_agents.projects import Projects
        from alfred_agents.project_files import ProjectFiles
        projects = Projects(store.db, files=ProjectFiles(settings.projects_dir) if settings.projects_dir else None)
        await projects.setup()
        n = await projects.export_all()      # cartelle dei progetti già esistenti
        if n:
            log.info("Officina: %d progetti scritti in %s", n, settings.projects_dir)
        from alfred_agents.traces import TraceStore
        traces = TraceStore(store.db, enabled=settings.traces)
        await traces.setup()
        from alfred_agents.health import HealthData
        health = HealthData(store.db)
        await health.setup()
        from alfred_agents.cookbook import Cookbook
        cookbook = Cookbook(store.db)
        await cookbook.setup()
        from alfred_agents.documents import DocumentReminders, Documents
        documents = Documents(store.db, os.getenv("ALFRED_SECRET_KEY") or None)
        await documents.setup()
        async def _first_user(fam):
            return next((u for u in await store.user_ids() if u.startswith(fam + "_")), None)
        if moved := await documents.import_travel_docs(_first_user):
            log.info("Documenti di viaggio spostati nella sezione Documenti (fuori dai modelli): %d", moved)
        if not documents.can_store_secrets:
            log.warning("ALFRED_SECRET_KEY non impostata: dei documenti si salvano solo tipo e scadenza, non numero e note")
        devops = DevOps()
        stack.push_async_callback(devops.aclose)
        from alfred_agents.mail_habits import MailHabits
        habits = MailHabits(store.db, google)
        await habits.setup()
        habits.start()                       # ogni 15 min: solo le differenze da Gmail, nessun modello
        stack.push_async_callback(habits.stop)
        briefing = BriefingBuilder(store, google, weather, settings.default_city, household, finance, trips, trains,
                                   habits, study, devops)
        fcm = FcmSender.from_env()
        if fcm is not None:
            stack.push_async_callback(fcm.aclose)
        else:
            log.warning("FIREBASE_SERVICE_ACCOUNT non impostato: niente notifiche push dal server")

        # biblioteca degli esperti: stessa Qdrant e stesso modello di embedding della memoria
        expert_library = None
        if getattr(memory, "enabled", False):
            from alfred_agents.experts.library import ExpertLibrary
            expert_library = ExpertLibrary(memory.client, memory.embedder)
            try:
                await expert_library.setup()
            except Exception:  # noqa: BLE001 — senza biblioteca l'esperto usa il web
                log.exception("Biblioteca degli esperti non disponibile")
                expert_library = None
        tools = build_tools(registry, concierge, recipes, google=google, actions=actions, briefing=briefing,
                            household=household, store=store, finance=finance, trips=trips, weather=weather,
                            flights=flights, trains=trains, study=study, devops=devops, cookbook=cookbook,
                            projects=projects, expert_library=expert_library, corpus_dir=settings.corpus_dir)
        brain = GroqBrain(settings, registry, tools)
        # router nostro: registro delle decisioni (dati per addestrarlo) e modello locale (shadow/on/off)
        from alfred_agents.router_model import LocalRouter, RouterLog
        brain.route_log = RouterLog(store.db)
        await brain.route_log.setup()
        embedder = getattr(memory, "embedder", None)
        brain.local_router = LocalRouter(settings.router_model_path, settings.router_local,
                                         embed=embedder.dense if embedder is not None else None,
                                         embed_model=settings.dense_model, threshold=settings.router_threshold)
        if settings.router_local != "off" and brain.local_router.model is None:
            log.info("Router locale: nessun modello in %s (si crea con scripts/train_router.py); "
                     "intanto registro le decisioni", settings.router_model_path)
        graph = build_graph(brain, registry, settings.history_kept, checkpointer=saver,
                            expert_timeout=settings.expert_timeout)
        log.info("Alfred pronto · %s · %s", describe("esperti", settings.model), describe("router", settings.fast_model))
        log.info("Ragionamento: esperti format=%s effort=%s · router effort=%s",
                 settings.reasoning_format, settings.reasoning_effort, settings.fast_reasoning_effort)
        svc = AlfredService(settings, store, memory, registry, brain, graph, concierge, food,
                            google=google, actions=actions, briefing=briefing, fcm=fcm, household=household,
                            trips=trips, products=products, study=study, documents=documents,
                            cookbook=cookbook, projects=projects, health=health, traces=traces)
        # ricerche approfondite: in background, con consegna in chat e file sul server se richiesto
        from alfred_agents import research as research_mod
        svc.researches = research_mod.ResearchStore(store.db)
        await svc.researches.setup()
        from pathlib import Path as _Path
        svc.files_root = _Path(settings.projects_dir) if settings.projects_dir else None
        research_mod.configure(research_mod.ResearchRunner(
            svc.researches, research_mod.DeepResearcher(brain.worker), svc.deliver_research,
            notify_progress=svc.research_progress, max_per_day=settings.research_max_per_day))
        # allarmi del server agli amministratori (DEVOPS_ADMINS), una volta per problema
        async def _alarm(uid, title, body):
            pushed = await svc.push(uid, title, body)
            await svc.hub.broadcast(uid, P.envelope(P.CHAT_REPLY, {"text": f"{title}\n{body}", "agent": "DevOps",
                                                                   "pushed": pushed, "notify": True}))
        devops.notify = _alarm
        devops.start()
        stack.push_async_callback(devops.stop)
        doc_reminders = DocumentReminders(documents, svc.document_reminder, svc.family_users,
                                          lambda uid: store.timezone(uid, settings.timezone))
        doc_reminders.start()
        from alfred_agents.monthly import MonthlyReports, MonthlyScheduler
        svc.reports = MonthlyReports(store.db, store, brain, registry, study)
        await svc.reports.setup()
        monthly = MonthlyScheduler(svc.reports, svc.deliver_report, store.user_ids,
                                   lambda uid: store.timezone(uid, settings.timezone))
        monthly.start()
        stack.push_async_callback(monthly.stop)
        stack.push_async_callback(doc_reminders.stop)
        scheduler = BriefingScheduler(svc)
        scheduler.start()
        stack.push_async_callback(scheduler.stop)
        if settings.proactive:
            svc.proactive = ProactiveEngine(svc)
            svc.proactive.start()
            stack.push_async_callback(svc.proactive.stop)
        yield auth, svc


def create_app(services=build_services) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with services() as (auth, svc):
            app.state.auth, app.state.alfred = auth, svc
            yield
            for t in list(svc.tasks):  # turni ancora in corso alla chiusura
                t.cancel()

    app = FastAPI(title="Alfred", lifespan=lifespan)

    @app.get("/health")
    async def health():
        svc: AlfredService = app.state.alfred
        return {"ok": True, "memory": svc.memory.enabled, "food": svc.food is not None,
                "skills": list(svc.registry.skills)}

    @app.get("/oauth/google/callback", response_class=HTMLResponse)
    async def google_callback(state: str = "", code: str = "", error: str = ""):
        from alfred_google import GoogleNotConnected
        svc: AlfredService = app.state.alfred
        if error or not code:
            return _page("Collegamento annullato", "Non è stato collegato nulla. Puoi riprovare dall'app.", ok=False)
        if svc.google is None:
            return _page("Google non configurato", "Il server non è configurato per Google.", ok=False)
        try:
            user_id, email, missing = await svc.google.auth.finish(state, code)
        except GoogleNotConnected as e:
            return _page("Collegamento non riuscito", html.escape(str(e)), ok=False)
        await svc.on_google_connected(user_id, email, missing)
        note = ("<p>Attenzione: non hai concesso " + " e ".join(
            "il calendario" if "calendar" in m else "la posta" for m in missing) +
            ". Ricollega e spunta tutti i permessi.</p>") if missing else ""
        return _page("Account Google collegato", f"{html.escape(email or '')} è collegato ad Alfred. "
                                                  f"Puoi chiudere questa pagina e tornare all'app.{note}")

    @app.websocket("/ws/agent")
    async def ws_agent(websocket: WebSocket):
        auth: Authenticator = app.state.auth
        svc: AlfredService = app.state.alfred
        user = auth.authenticate(websocket.headers.get("authorization"))
        await websocket.accept()
        if user is None:
            # 4401 = token non valido: l'app smette di ritentare e chiede di controllare le impostazioni
            await websocket.close(code=4401, reason="unauthorized")
            return
        device = websocket.query_params.get("deviceId", "")
        conn = Connection(websocket.send_text, user, device)
        await svc.hub.add(conn)
        log.info("[CONNESSO] user=%s device=%s", user.id, device or "-")
        await svc.on_connect(conn)
        try:
            while True:
                await svc.handle_raw(conn, await websocket.receive_text())
        except WebSocketDisconnect:
            log.info("[DISCONNESSO] user=%s", user.id)
        except Exception:
            log.exception("[ERRORE WS] user=%s", user.id)
        finally:
            svc.hub.remove(conn)

    return app


def _page(title: str, body: str, ok: bool = True) -> str:
    color = "#F57C00" if ok else "#C62828"
    return (f"<!doctype html><html lang='it'><meta charset='utf-8'><meta name='viewport' "
            f"content='width=device-width,initial-scale=1'><title>{html.escape(title)}</title>"
            f"<body style='font-family:sans-serif;max-width:480px;margin:15vh auto;padding:0 20px;color:#222'>"
            f"<h1 style='color:{color}'>{html.escape(title)}</h1><p>{body}</p></body></html>")


app = create_app()


if __name__ == "__main__":
    # niente reload in produzione: riavvierebbe il server (e i turni in corso) a ogni modifica di file
    uvicorn.run("rest_new:app", host="0.0.0.0", port=int(os.getenv("PORT", "8088")),
                ws_max_size=4 * 1024 * 1024, log_level="info")
