"""Server di Alfred: FastAPI + WebSocket nel protocollo dell'app.

Avvio:
    uvicorn rest_new:app --host 0.0.0.0 --port 8088
L'app si collega a  wss://<host>/ws/agent  con header  Authorization: Bearer <token>.
"""
from __future__ import annotations

import logging
import os
import asyncio
import re
import time
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import httpx

from dotenv import load_dotenv

load_dotenv()

import html  # noqa: E402

import uvicorn  # noqa: E402
from fastapi import FastAPI, Header, HTTPException, Request, Response, WebSocket, WebSocketDisconnect  # noqa: E402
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
        from alfred_agents import contacts as contacts_mod
        contacts = contacts_mod.Contacts(store.db)   # rubrica del telefono: la collega all'hub qui sotto
        await contacts.setup()
        contacts_mod.configure(contacts)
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
        # controllo delle chiavi: età, chiavi esposte, chiavi nei log (mai mostrate: solo impronte)
        from alfred_agents.secrets_audit import SecretsAudit
        devops.secrets = SecretsAudit(store.db)
        await devops.secrets.setup()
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
        # ultima rete del router: somiglianza di significato con le frasi di esempio (stesso embedding della memoria)
        if settings.router_semantic and embedder is not None:
            from alfred_agents.semantic_router import SemanticRouter
            brain.semantic = SemanticRouter(
                embedder.dense, set(registry.experts), settings.skills_dir / "alfred" / "SKILL.md",
                Path(__file__).parent / "alfred_agents" / "data" / "router_seed.jsonl",
                Path(settings.db_path).parent / "router_seed_learned.jsonl",
                threshold=settings.router_semantic_threshold, margin=settings.router_semantic_margin)
        # documenti dati apposta ad Alfred su Google Drive: Biblioteca personale e «Da analizzare» (drive_docs.py)
        from alfred_agents import drive_docs as drive_docs_mod
        drive_docs = drive_docs_mod.DriveDocs(
            store.db, google if gcfg.enabled else None,
            client=memory.client if getattr(memory, "enabled", False) else None,
            embedder=getattr(memory, "embedder", None) if getattr(memory, "enabled", False) else None,
            llm=brain.worker, users=store.user_ids,
            interval_s=float(os.getenv("DRIVE_DOCS_INTERVAL_H", "3")) * 3600)
        try:
            await drive_docs.setup()
        except Exception:  # noqa: BLE001 — senza la collection la Biblioteca non si cerca, l'analisi funziona
            log.exception("Biblioteca su Drive: indice non disponibile")
            drive_docs.client = None
        drive_docs_mod.configure(drive_docs)
        if gcfg.enabled:
            drive_docs.start()
            stack.push_async_callback(drive_docs.stop)
        graph = build_graph(brain, registry, settings.history_kept, checkpointer=saver,
                            expert_timeout=settings.expert_timeout)
        log.info("Alfred pronto · %s · %s", describe("esperti", settings.model), describe("router", settings.fast_model))
        log.info("Ragionamento: esperti format=%s effort=%s · router effort=%s",
                 settings.reasoning_format, settings.reasoning_effort, settings.fast_reasoning_effort)
        svc = AlfredService(settings, store, memory, registry, brain, graph, concierge, food,
                            google=google, actions=actions, briefing=briefing, fcm=fcm, household=household,
                            trips=trips, products=products, study=study, documents=documents,
                            cookbook=cookbook, projects=projects, health=health, traces=traces,
                            contacts=contacts)
        contacts.hub = svc.hub
        svc.drive_docs = drive_docs
        # comandi al telefono: sveglie, timer, «Non disturbare» e silenzioso negli impegni (device_control.py)
        from alfred_agents import device_control as device_mod
        svc.device_control = device_mod.DeviceControl(svc.hub, store, fcm=fcm, google=google if gcfg.enabled else None,
                                                      default_tz=settings.timezone)
        device_mod.configure(svc.device_control)
        # foto in chat e PDF scansionati: il modello di visione guarda (photo.py)
        from alfred_agents.photo import PhotoReader
        try:
            svc.photo = PhotoReader() if os.getenv("GROQ_API_KEY") else None
        except Exception:  # noqa: BLE001 — senza, le foto in chat rispondono «non attiva»
            log.exception("Lettura delle foto non disponibile")
            svc.photo = None
        drive_docs.photo = svc.photo
        # piano della settimana: la domenica sera la proposta, approvazione con un tocco (week_planner.py)
        from alfred_agents import week_planner as week_mod
        svc.week_planner = week_mod.WeekPlanner(svc)
        week_mod.configure(svc.week_planner)
        svc.week_planner.start()
        stack.push_async_callback(svc.week_planner.stop)
        # abbonamenti e bollette: ricevute email (solo se accese) e app di finanza (subscriptions.py)
        from alfred_agents import subscriptions as subs_mod
        svc.subscriptions = subs_mod.Subscriptions(store.db, store, google=google if gcfg.enabled else None,
                                                   finance=finance if finance.enabled else None,
                                                   extractor=brain.structured(subs_mod.ReceiptBatch),
                                                   svc=svc)
        await svc.subscriptions.setup()
        subs_mod.configure(svc.subscriptions)
        svc.subscriptions.start()
        stack.push_async_callback(svc.subscriptions.stop)
        # notifiche delle altre app: pacchi, spese della carta, messaggi con un impegno (app_notifications.py)
        from alfred_agents import app_notifications as appnot_mod
        svc.app_notifications = appnot_mod.AppNotifications(store.db, svc,
                                                            extractor=brain.structured(appnot_mod.MessageIntent))
        await svc.app_notifications.setup()
        appnot_mod.configure(svc.app_notifications)
        # correzioni al riconoscimento del cibo, passate alle analisi successive (alfred_food/corrections.py)
        from alfred_food.corrections import FoodCorrections
        svc.food_corrections = FoodCorrections(store.db)
        await svc.food_corrections.setup()
        # luoghi: arrivi e partenze dai posti definiti dall'utente (places.py)
        from alfred_agents import places as places_mod
        svc.places = places_mod.Places(store.db, svc, contact=os.getenv("CORPUS_CONTACT", ""))
        await svc.places.setup()
        places_mod.configure(svc.places)
        if svc.overview is not None:
            svc.overview.places = svc.places
        # «esci adesso»: prossimo impegno con un luogo → quando partire (leave_by.py)
        from alfred_agents import leave_by as leave_mod
        svc.leave_by = leave_mod.LeaveBy(svc)
        leave_mod.configure(svc.leave_by)
        svc.leave_by.start()
        stack.push_async_callback(svc.leave_by.stop)
        svc.device_control.start()
        stack.push_async_callback(svc.device_control.stop)
        # Alfred può ingaggiare un esperto saltato dal router: lavora in background e risponde in chat
        from alfred_agents import delegate as delegate_mod
        delegate_mod.configure(svc.delegate, {n: sk.label for n, sk in registry.experts.items()})
        # ricerche approfondite: in background, con consegna in chat e file sul server se richiesto
        from alfred_agents import research as research_mod
        svc.researches = research_mod.ResearchStore(store.db)
        await svc.researches.setup()
        # piani di business salvati: sezione Business, PDF e copia su Drive (business_plans.py)
        from alfred_agents import business_plans as bplans_mod
        svc.business_plans = bplans_mod.BusinessPlans(store.db)
        await svc.business_plans.setup()
        bplans_mod.configure(svc.business_plans)
        from pathlib import Path as _Path
        svc.files_root = _Path(settings.projects_dir) if settings.projects_dir else None
        research_mod.configure(research_mod.ResearchRunner(
            svc.researches, research_mod.DeepResearcher(brain.worker), svc.deliver_research,
            notify_progress=svc.research_progress, max_per_day=settings.research_max_per_day))
        # contatore dei consumi AI (token, secondi di GPU, costo stimato)
        from alfred_agents import usage as usage_mod
        await usage_mod.METER.setup(store.db)
        usage_mod.set_labels({n: s.label for n, s in registry.skills.items()})
        # costruzione dei modelli 3D in diretta (ologramma "in costruzione" nell'app)
        from alfred_agents.cad import tools as cad_tools
        cad_tools.configure_progress(svc.cad_progress)
        # scansione del corpo (Personal Trainer): misure, foto, avatar 3D; file su /files/body/
        from alfred_agents.body.store import BodyStore
        from alfred_agents.body import tools as body_tools
        svc.bodyscans = BodyStore(store.db)
        await svc.bodyscans.setup()
        body_tools.configure(svc.bodyscans)
        if food is not None:
            from alfred_agents.body.scan import make_body_vision
            svc.body_vision = make_body_vision(food.cfg)
        # laboratorio di scoperta: missioni evolutive in background (una per utente alla volta)
        from alfred_agents.discovery import engine as disc_engine
        from alfred_agents.discovery import runner as disc_runner
        disc_store = disc_engine.DiscoveryStore(store.db)
        await disc_store.setup()
        await disc_store.mark_interrupted()
        disc_runner.configure(disc_runner.DiscoveryRunner(
            disc_store, disc_runner.make_llm(settings, brain.local_llm if settings.local_llm_url else None),
            settings.projects_dir, svc.deliver_discovery, projects=projects,
            parallel=int(os.getenv("DISCOVERY_PARALLEL", "2"))))
        # allarmi del server agli amministratori (DEVOPS_ADMINS), una volta per problema
        async def _alarm(uid, title, body):
            pushed = await svc.push(uid, title, body)
            await svc.hub.broadcast(uid, P.envelope(P.CHAT_REPLY, {"text": f"{title}\n{body}", "agent": "DevOps",
                                                                   "pushed": pushed, "notify": True}))
        devops.notify = _alarm
        devops.start()
        stack.push_async_callback(devops.stop)
        # sicurezza del server: eventi della Sentinella sull'host (sentinel/sentinella.py → POST /security/events)
        from alfred_agents import security as security_mod
        security = security_mod.Security(store.db)
        await security.setup()
        security.admins, security.docker = devops.admins, devops.docker

        async def _security_alarm(uid, title, text, suggestion=None):
            pushed = await svc.push(uid, title, text.split("\n", 1)[0][:180], tag="security")
            payload = {"text": f"**{title}**\n{text}", "agent": "Sicurezza", "pushed": pushed, "notify": True}
            if suggestion:
                payload["suggestion"] = suggestion
            await svc.hub.broadcast(uid, P.envelope(P.CHAT_REPLY, payload))
        security.notify = _security_alarm
        security_mod.configure(security)
        briefing.security = security
        app.state.security = security
        security.start()
        stack.push_async_callback(security.stop)
        # autonomia: autorizzazioni permanenti + registro con annulla (autonomy.py)
        from alfred_agents import autonomy as autonomy_mod
        svc.autonomy = autonomy_mod.Autonomy(store.db)
        await svc.autonomy.setup()
        autonomy_mod.configure(svc.autonomy)

        async def _undo_event(uid, data):   # annulla "evento creato": lo toglie dal calendario
            await google.calendar.delete(uid, data["eventId"])
            return f"Tolto dal calendario: {data.get('title', 'evento')}"
        autonomy_mod.register_undo("calendar.event", _undo_event)
        # pulizia del server: doppioni, file vecchi o orfani, con cestino (cleanup.py)
        if settings.projects_dir:
            from alfred_agents import cleanup as cleanup_mod

            async def _project_ids():
                from alfred_agents.project_files import ProjectFiles
                pf = ProjectFiles(settings.projects_dir)
                cur = await store.db.execute("SELECT user_id, id FROM projects")
                out: dict[str, set[int]] = {}
                for uid, pid in await cur.fetchall():
                    out.setdefault(pf.user_dir(uid).name, set()).add(pid)
                return out
            cleaner = cleanup_mod.Cleanup(settings.projects_dir, _project_ids, memory=memory,
                                          memory_base=settings.qdrant_collection)
            cleanup_mod.configure(cleaner, lambda uid: uid in devops.admins)

            async def _cleanup_alarm(text):
                for uid in devops.admins:
                    await svc.notify_user(uid, "🧹 Pulizia del server", text, tag="cleanup")
            cleaner.notify = _cleanup_alarm
            cleaner.start()
            stack.push_async_callback(cleaner.stop)
            devops.cleaner = cleaner              # disco quasi pieno: svuota il cestino scaduto da solo
        # backup notturni cifrati, copia su Google Drive, prova di ripristino la domenica (backup.py)
        from alfred_agents import backup as backup_mod
        data_dir = Path(settings.db_path).parent
        admins = sorted(devops.admins)
        drive_user = (os.getenv("BACKUP_GOOGLE_USER", "").replace("/", "_", 1) or (admins[0] if admins else None))
        from alfred_google import DRIVE_SCOPE
        svc.backup = backup_mod.Backup(
            backup_mod.Sources(data_dir, backup_mod.find_databases(data_dir, [settings.db_path, settings.checkpoint_db]),
                               Path(settings.projects_dir) if settings.projects_dir else None,
                               settings.qdrant_url, settings.qdrant_api_key),
            Path(os.getenv("BACKUP_DIR") or data_dir / "backup"), os.getenv("BACKUP_KEY") or None,
            tz=settings.timezone, at=os.getenv("BACKUP_TIME", "03:30"),
            drive=google.drive if gcfg.enabled else None, drive_user=drive_user,
            has_drive_scope=lambda uid: google_auth.has_scope(uid, DRIVE_SCOPE))
        backup_mod.configure(svc.backup, lambda uid: uid in devops.admins)
        devops.backup = svc.backup
        devops.autonomy = svc.autonomy
        if os.getenv("BACKUP", "on").lower() not in ("off", "0", "false"):
            svc.backup.start()
            stack.push_async_callback(svc.backup.stop)
        # modelli vocali Vosk per l'app: scaricati una volta sul server, l'app li prende da qui (voice_models.py)
        from alfred_agents.voice_models import VoiceModels
        svc.voice_models = VoiceModels(Path(os.getenv("VOICE_MODELS_DIR") or Path(settings.db_path).parent / "voice_models"))
        svc._spawn(svc.voice_models.ensure())
        # voce di Alfred generata sul server (Google Chirp 3 HD / Neural2), frase per frase (tts.py)
        from alfred_agents.tts import GoogleTTS
        svc.tts = GoogleTTS.from_env(Path(settings.db_path).parent)
        if svc.tts is not None:
            stack.push_async_callback(svc.tts.aclose)
        else:
            log.info("Voce di Google non configurata (GOOGLE_TTS_API_KEY o FIREBASE_SERVICE_ACCOUNT): il telefono usa "
                     "la voce di Android")
        # obiettivi lunghi (goals.py): piani a passi che Alfred segue per giorni, in background
        from alfred_agents import goals as goals_mod
        svc.goals = goals_mod.GoalStore(store.db)
        await svc.goals.setup()
        goals_mod.configure(svc.goals, {n: sk.label for n, sk in registry.experts.items()}, settings.timezone)
        briefing.goals = svc.goals
        svc.goal_runner = goals_mod.GoalRunner(svc.goals, svc.run_goal_step,
                                               lambda uid, title, text: svc.notify_user(uid, title, text, tag="goal"),
                                               tz=settings.timezone)
        svc.goal_runner.start()
        stack.push_async_callback(svc.goal_runner.stop)
        # clienti potenziali (leads.py): ricerca su Google Places, analisi dei siti, sezione Clienti, richiami
        from alfred_agents import leads as leads_mod
        leads_http = httpx.AsyncClient(timeout=20)
        stack.push_async_callback(leads_http.aclose)
        lead_store = leads_mod.LeadStore(store.db)
        await lead_store.setup()
        svc.leads = leads_mod.Leads(lead_store, leads_mod.PlacesSearch(leads_http), leads_http)

        async def _lead_notify(uid, title, text, suggestion=None):
            pushed = await svc.push(uid, title, text[:180], tag="leads")
            payload = {"text": f"**{title}**\n{text}", "agent": "Business", "pushed": pushed, "notify": True}
            if suggestion:
                payload["suggestion"] = suggestion
            await svc.hub.broadcast(uid, P.envelope(P.CHAT_REPLY, payload))
        svc.leads.notify, svc.leads.on_change = _lead_notify, svc.push_leads
        leads_mod.configure(svc.leads)
        svc.leads.start()
        stack.push_async_callback(svc.leads.stop)
        # seconda entrata (side_income.py): profilo, idee in classifica, guadagni del mese
        from alfred_agents import side_income as income_mod
        svc.income = income_mod.IncomeStore(store.db)
        await svc.income.setup()
        income_mod.configure(svc.income, svc.push_income)
        briefing.income = svc.income
        # fili aperti delle conversazioni (threads.py): card «Riprendi», contesto, briefing
        from alfred_agents import threads as threads_mod
        svc.threads = threads_mod.ThreadStore(store.db)
        await svc.threads.setup()
        threads_mod.configure(svc.threads, svc.push_threads)
        briefing.threads = svc.threads
        svc.thread_tracker = threads_mod.ThreadTracker(svc.threads, brain.structured(threads_mod.ThreadNote).ainvoke,
                                                       on_change=svc.push_threads)
        svc.thread_tracker.start()
        stack.push_async_callback(svc.thread_tracker.stop)
        # regole «quando… allora…» (triggers.py): email nuove, orari, dispensa, problemi del server
        from alfred_agents import triggers as triggers_mod
        svc.triggers = triggers_mod.Triggers(store.db, household, lambda uid: store.timezone(uid, settings.timezone))
        await svc.triggers.setup()
        svc.triggers.run_ask = svc.run_trigger
        svc.triggers.notify = svc.notify_user
        svc.triggers.notify_rule = svc.notify_rule     # avvisi delle regole: con il numero, in cronologia
        triggers_mod.configure(svc.triggers)
        async def _on_new_mail(uid, data):
            # avviso subito per le email davvero importanti (mail_triage), poi le regole «quando… allora…»
            try:
                await svc.mail_alert(uid, data, habits)
            except Exception:  # noqa: BLE001
                log.exception("Avviso email importante non riuscito")
            await svc.triggers.emit(uid, "email.received", data)
            try:                                   # passi di obiettivi in attesa di questa risposta
                await svc.goal_runner.on_email(uid, data)
            except Exception:  # noqa: BLE001
                log.exception("Obiettivi: email non controllata")
            if svc.leads is not None:              # un cliente potenziale contattato ha risposto?
                try:
                    await svc.leads.on_email(uid, data)
                except Exception:  # noqa: BLE001
                    log.exception("Lead: email non controllata")
        habits.on_new = _on_new_mail
        devops.on_problem = lambda uid, prob: svc.triggers.emit(uid, "server.problem", {
            "problem": prob, "day": time.strftime("%Y-%m-%d")})
        svc.triggers.start()
        stack.push_async_callback(svc.triggers.stop)
        # abitudini: quello che chiedi sempre allo stesso modo diventa una regola proposta (routine_miner.py)
        from alfred_agents import routine_miner as routine_mod
        svc.routine = routine_mod.RoutineMiner(store.db, svc)
        await svc.routine.setup()
        routine_mod.configure(svc.routine)
        svc.routine.start()
        stack.push_async_callback(svc.routine.stop)
        # revisione notturna degli errori (review.py): esempi al router, lezioni da approvare, collaudo
        if os.getenv("REVIEW", "on").lower() != "off" and getattr(traces, "enabled", False):
            from alfred_agents import review as review_mod
            from alfred_agents.brain import StructuredFormatter, _Robust
            from alfred_agents.usage import meter
            from langchain_groq import ChatGroq
            rv_llm = ChatGroq(model=settings.model, temperature=0, max_tokens=4096, max_retries=2,
                              **meter("revisione"))
            rv_an = _Robust(rv_llm.with_structured_output(review_mod.Diagnoses), StructuredFormatter(settings),
                            review_mod.Diagnoses)

            async def _analyze(prompt):
                from langchain_core.messages import HumanMessage
                return await rv_an.ainvoke([HumanMessage(content=prompt)])

            async def _route(text):
                from langchain_core.messages import HumanMessage
                r = await brain.route([HumanMessage(content=text)], "")
                return [a.expert for a in r.assignments]
            svc.review = review_mod.Review(
                store.db, Path(settings.db_path).parent, traces=traces, analyze=_analyze, route=_route,
                experts={n: sk.label for n, sk in registry.skills.items()},
                hour=int(os.getenv("REVIEW_HOUR", "3")), tz=settings.timezone)
            await svc.review.setup()
            svc.review.admins = sorted({a.strip().replace("/", "_", 1) for a in os.getenv("REVIEW_ADMINS", "").split(",")
                                        if a.strip()} or devops.admins)
            svc.review.deliver = svc.review_deliver
            svc.review.propose = svc.review_propose
            review_mod.configure(svc.review)
            svc.review.start()
            stack.push_async_callback(svc.review.stop)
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

        async def _plan_moves_loop():   # allenamenti spostati "solo per questa settimana": la scheda torna com'era
            while True:
                try:
                    await svc.revert_all_temp_moves()
                except Exception:  # noqa: BLE001
                    log.exception("Controllo degli spostamenti della scheda non riuscito")
                await asyncio.sleep(1800)
        moves_task = asyncio.create_task(_plan_moves_loop())

        async def _stop_moves():
            moves_task.cancel()
        stack.push_async_callback(_stop_moves)
        # aggiornamento automatico dell'app Android: CI → /data/app/android → annuncio alle app (app_updates.py)
        from alfred_agents.app_updates import AppUpdates
        svc.app_updates = AppUpdates(Path(settings.app_updates_dir or Path(settings.db_path).parent / "app" / "android"))
        updates_task = asyncio.create_task(svc.app_updates.watch(svc.announce_app_update))

        async def _stop_updates():
            updates_task.cancel()
        stack.push_async_callback(_stop_updates)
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

    @app.post("/voice/transcribe")
    async def voice_transcribe(request: Request, authorization: str | None = Header(default=None)):
        """Comando vocale (WAV o PCM 16 kHz mono) → testo con Whisper di Groq (alfred_agents/voice.py)."""
        from alfred_agents import voice
        auth: Authenticator = app.state.auth
        if auth.authenticate(authorization) is None:
            raise HTTPException(status_code=401)
        if not voice.enabled():
            raise HTTPException(status_code=503, detail="trascrizione sul server spenta")
        audio = await request.body()
        if len(audio) > voice.MAX_AUDIO:
            raise HTTPException(status_code=413)
        if len(audio) < voice.MIN_AUDIO:
            return {"text": ""}
        try:
            return {"text": await voice.transcribe(audio)}
        except httpx.HTTPError as e:
            log.warning("Trascrizione vocale non riuscita: %s", e)
            raise HTTPException(status_code=502, detail="trascrizione non disponibile") from None

    @app.get("/voice/models")
    async def voice_models_list(authorization: str | None = Header(default=None)):
        """Modelli vocali Vosk pronti per l'app (nome, versione, dimensione, impronta)."""
        if app.state.auth.authenticate(authorization) is None:
            raise HTTPException(status_code=401)
        vm = getattr(app.state.alfred, "voice_models", None)
        return {"models": vm.manifest() if vm else []}

    @app.get("/voice/models/{name}.zip")
    async def voice_models_file(name: str, authorization: str | None = Header(default=None)):
        from fastapi.responses import FileResponse
        from alfred_agents.voice_models import MODELS
        if app.state.auth.authenticate(authorization) is None:
            raise HTTPException(status_code=401)
        vm = getattr(app.state.alfred, "voice_models", None)
        if vm is None or name not in MODELS or not any(m["name"] == name for m in vm.manifest()):
            raise HTTPException(status_code=404)
        return FileResponse(vm.path(name), media_type="application/zip", filename=f"{name}.zip")

    @app.get("/voice/tts/info")
    async def voice_tts_info(authorization: str | None = Header(default=None)):
        """La voce del server: attiva o no, voce predefinita, voci tra cui scegliere, consumi del mese."""
        from alfred_agents import tts as tts_mod
        if app.state.auth.authenticate(authorization) is None:
            raise HTTPException(status_code=401)
        t = getattr(app.state.alfred, "tts", None)
        if t is None:
            return {"enabled": False, "voices": tts_mod.VOICES}
        u = t.usage()
        return {"enabled": True, "voice": t.voice, "voices": tts_mod.VOICES,
                "usage": {"month": u["month"], "chars": u["chars"], "limit": t.monthly_chars, "cached": u["cached"]}}

    @app.post("/voice/tts")
    async def voice_tts(body: dict, authorization: str | None = Header(default=None)):
        """Audio MP3 di una frase con la voce di Alfred (alfred_agents/tts.py)."""
        from alfred_agents import tts as tts_mod
        if app.state.auth.authenticate(authorization) is None:
            raise HTTPException(status_code=401)
        t = getattr(app.state.alfred, "tts", None)
        if t is None:
            raise HTTPException(status_code=503, detail="voce del server non configurata")
        text = str(body.get("text") or "")
        if not text.strip() or len(text) > tts_mod.MAX_TEXT:
            raise HTTPException(status_code=400, detail="testo vuoto o troppo lungo")
        try:
            audio = await t.synth(text, body.get("voice"), float(body.get("rate") or 1.0))
        except tts_mod.LimitReached as e:
            raise HTTPException(status_code=429, detail=str(e)) from None
        except (httpx.HTTPError, KeyError, ValueError) as e:
            log.warning("Voce del server non riuscita: %s", e)
            raise HTTPException(status_code=502, detail="voce non disponibile") from None
        return Response(content=audio, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/security/events")
    async def security_events(request: Request, authorization: str | None = Header(default=None)):
        """Eventi della Sentinella dall'host (sentinel/sentinella.py), con il token SENTINEL_TOKEN."""
        from alfred_agents.security import handle_events
        status, body = await handle_events(getattr(app.state, "security", None), os.getenv("SENTINEL_TOKEN", ""),
                                           authorization, await request.body())
        if status != 200:
            raise HTTPException(status_code=status)
        return body

    @app.post("/device/event")
    async def device_event(request: Request, authorization: str | None = Header(default=None)):
        """Messaggi del telefono quando l'app non è collegata (svegliata da una notifica Firebase): stesso formato
        del WebSocket, {type, payload}. Per ora: esito dei comandi (device.result) e impostazioni."""
        user = app.state.auth.authenticate(authorization)
        if user is None:
            raise HTTPException(status_code=401)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(status_code=400) from None
        t, payload = (body or {}).get("type"), (body or {}).get("payload")
        if t not in (P.DEVICE_RESULT, P.DEVICE_SETTINGS, P.PLACE_EVENT, P.APP_NOTIFICATION) or \
                not isinstance(payload, dict):
            raise HTTPException(status_code=400)
        await app.state.alfred.on_device(user.id, t, payload)
        return {"ok": True}

    @app.get("/health")
    async def health():
        svc: AlfredService = app.state.alfred
        return {"ok": True, "version": os.getenv("ALFRED_VERSION", "dev"), "memory": svc.memory.enabled,
                "food": svc.food is not None,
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

    @app.get("/files/cad/{cad_id}/{fname}")
    async def cad_file(cad_id: int, fname: str, authorization: str | None = Header(default=None)):
        """File di un modello 3D (tavola PNG, GLB per il visore, STL, STEP) per l'app: solo i progetti dell'utente."""
        auth: Authenticator = app.state.auth
        svc: AlfredService = app.state.alfred
        user = auth.authenticate(authorization)
        if user is None:
            raise HTTPException(status_code=401)
        if svc.projects is None or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", fname):
            raise HTTPException(status_code=404)
        data = await svc.projects.cad_file(user.id, cad_id, fname)
        if data is None:
            raise HTTPException(status_code=404)
        media = {"png": "image/png", "glb": "model/gltf-binary", "stl": "model/stl", "step": "model/step",
                 "py": "text/x-python"}.get(fname.rsplit(".", 1)[-1].lower(), "application/octet-stream")
        return Response(content=data, media_type=media, headers={
            "Cache-Control": "private, max-age=300",
            "Content-Disposition": f'inline; filename="{fname}"'})

    @app.get("/usage")
    async def usage(days: int = 30, only_me: bool = False, authorization: str | None = Header(default=None)):
        """Consumi dei modelli AI: totale, proiezione al mese, per agente, per modello, per giorno (e per utente)."""
        auth: Authenticator = app.state.auth
        svc: AlfredService = app.state.alfred
        user = auth.authenticate(authorization)
        if user is None:
            raise HTTPException(status_code=401)
        return await svc.usage_report(user.id, days, only_me)

    @app.get("/files/pcb/{pcb_id}.zip")
    async def pcb_file(pcb_id: int, authorization: str | None = Header(default=None)):
        """Il progetto KiCad di un circuito stampato dell'Officina (zip), solo del proprietario."""
        auth: Authenticator = app.state.auth
        svc: AlfredService = app.state.alfred
        user = auth.authenticate(authorization)
        if user is None:
            raise HTTPException(status_code=401)
        if svc.projects is None:
            raise HTTPException(status_code=404)
        found = await svc.projects.pcb_zip(user.id, pcb_id)
        if found is None:
            raise HTTPException(status_code=404)
        name, data = found
        return Response(content=data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}-kicad.zip"'})

    @app.get("/app/android/latest.json")
    async def android_latest(authorization: str | None = Header(default=None)):
        """Ultima versione dell'app Android pubblicata dal CI (solo per la famiglia)."""
        auth: Authenticator = app.state.auth
        svc: AlfredService = app.state.alfred
        if auth.authenticate(authorization) is None:
            raise HTTPException(status_code=401)
        rel = svc.app_updates.latest() if getattr(svc, "app_updates", None) else None
        if rel is None:
            raise HTTPException(status_code=404)
        return rel.to_dict()

    @app.get("/app/android/alfred.apk")
    async def android_apk(authorization: str | None = Header(default=None)):
        """L'APK dell'ultima versione: l'app ne controlla l'impronta SHA-256 prima di installarlo."""
        from fastapi.responses import FileResponse
        auth: Authenticator = app.state.auth
        svc: AlfredService = app.state.alfred
        if auth.authenticate(authorization) is None:
            raise HTTPException(status_code=401)
        rel = svc.app_updates.latest() if getattr(svc, "app_updates", None) else None
        if rel is None:
            raise HTTPException(status_code=404)
        return FileResponse(svc.app_updates.apk, media_type="application/vnd.android.package-archive",
                            filename=f"alfred-{rel.version_name}.apk", headers={"Cache-Control": "private, no-store"})

    @app.get("/files/study/{path_id}.pdf")
    async def study_file(path_id: int, kind: str = "corso", solutions: bool = True, topics: str = "",
                         authorization: str | None = Header(default=None)):
        """PDF del corso o scheda di esercizi di un percorso di studio, generato al volo, solo del proprietario."""
        auth: Authenticator = app.state.auth
        svc: AlfredService = app.state.alfred
        user = auth.authenticate(authorization)
        if user is None:
            raise HTTPException(status_code=401)
        if svc.study is None or kind not in ("corso", "esercizi"):
            raise HTTPException(status_code=404)
        try:
            tl = [int(x) for x in topics.split(",") if x.strip()] or None
        except ValueError:
            raise HTTPException(status_code=400) from None
        tz = await svc.store.timezone(user.id, svc.s.timezone)
        from datetime import datetime as _dt
        from zoneinfo import ZoneInfo as _Z
        found = await svc.study.pdf(user.id, path_id, kind, solutions, tl, _dt.now(_Z(tz)).date())
        if found is None:
            raise HTTPException(status_code=404)
        name, data = found
        return Response(content=data, media_type="application/pdf", headers={
            "Cache-Control": "private, no-store", "Content-Disposition": f'inline; filename="{name}"'})

    @app.get("/files/business/{plan_id}.pdf")
    async def business_file(plan_id: int, authorization: str | None = Header(default=None)):
        """PDF di un piano di business (business_pdf.py), generato al volo, solo del proprietario."""
        auth: Authenticator = app.state.auth
        svc: AlfredService = app.state.alfred
        user = auth.authenticate(authorization)
        if user is None:
            raise HTTPException(status_code=401)
        r = await svc.business_plans.get(user.id, plan_id) if svc.business_plans is not None else None
        if r is None:
            raise HTTPException(status_code=404)
        from alfred_agents.business_pdf import build, file_name
        return Response(content=build(r), media_type="application/pdf", headers={
            "Cache-Control": "private, no-store", "Content-Disposition": f'inline; filename="{file_name(r)}"'})

    @app.get("/files/body/{scan_id}/{fname}")
    async def body_file(scan_id: int, fname: str, authorization: str | None = Header(default=None)):
        """Foto, avatar 3D e tavola di una scansione del corpo: solo dell'utente che l'ha fatta."""
        auth: Authenticator = app.state.auth
        svc: AlfredService = app.state.alfred
        user = auth.authenticate(authorization)
        if user is None:
            raise HTTPException(status_code=401)
        if svc.bodyscans is None or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", fname):
            raise HTTPException(status_code=404)
        data = await svc.bodyscans.file(user.id, scan_id, fname)
        if data is None:
            raise HTTPException(status_code=404)
        media = {"png": "image/png", "jpg": "image/jpeg", "glb": "model/gltf-binary"}.get(
            fname.rsplit(".", 1)[-1].lower(), "application/octet-stream")
        return Response(content=data, media_type=media, headers={"Cache-Control": "private, max-age=600"})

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
                ws_max_size=8 * 1024 * 1024, log_level="info")
