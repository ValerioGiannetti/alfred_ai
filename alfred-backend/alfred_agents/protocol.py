"""Protocollo dell'app (Protocol.kt): ogni frame è {type, id, ts, payload}."""
from __future__ import annotations

import time
import uuid
from typing import Any

# client → server
CHAT_MESSAGE = "chat.message"
PLAN_REQUEST = "plan.request"
PLAN_CONFIRM = "plan.confirm"
PLAN_PROGRESS = "plan.progress"
PROACTIVE_FEEDBACK = "proactive.feedback"
# Documenti personali: solo app ↔ database, MAI verso i modelli
DOCUMENTS_REQUEST = "documents.request"     # client → server
DOCUMENTS_UPDATE = "documents.update"       # client → server: {op: save|delete, doc | id}
DOCUMENTS_DATA = "documents.data"           # server → client: {documents, kinds, secretsEnabled}
DOCUMENTS_REMINDER = "documents.reminder"   # server → client: {id, title, text} (fuori dalla chat)   # client → server: {id, accepted} su una proposta di Alfred
CONCIERGE_PREFIX = "concierge."
DEVICE_REGISTER = "device.register"
FOOD_ANALYZE = "food.analyze"
MEAL_LOG = "meal.log"
MEAL_ADD = "meal.add"   # server → client: pasto registrato dalla chat, l'app lo salva nel diario (e manda meal.log)
BODY_REQUEST = "body.request"   # client → server: peso, altezza e BMI
BODY_UPDATE = "body.update"     # client → server: {weightKg?, heightCm?}
BODY_DATA = "body.data"         # server → client: {weightKg, heightCm, age, bmi…, history}
# scansione del corpo (Personal Trainer): foto + misure → composizione, obiettivi, avatar 3D; file su /files/body/
BODYSCAN_RUN = "bodyscan.run"         # client → server: {front, side?, mime, sex, age, heightCm, weightKg, waistCm,
                                      #   neckCm, hipCm?, activity, goal, trainingYears, biaBf?}
BODYSCAN_LIST = "bodyscan.list"       # client → server: {}
BODYSCAN_DELETE = "bodyscan.delete"   # client → server: {id?} (senza id: tutte)
BODYSCAN_RESULT = "bodyscan.result"   # server → client: {scan, text} oppure errore
BODYSCAN_DATA = "bodyscan.data"       # server → client: {scans: […]}
CHAT_HISTORY_REQUEST = "chat.history.request"   # client → server: {since?, before?, limit?} (ms)
CHAT_HISTORY = "chat.history"                   # server → client: {messages: [{id, fromMe, text, agent, ts}], hasMore}
CHAT_CLEAR = "chat.clear"                       # client → server: nuova conversazione (Alfred dimentica la chat)
CHAT_CLEARED = "chat.cleared"                   # server → tutti i dispositivi dell'utente
# Ricettario di famiglia
RECIPES_REQUEST = "recipes.request"   # client → server
RECIPES_UPDATE = "recipes.update"     # client → server: {op: save|unsave|delete|add|to_shopping, id | recipe}
RECIPES_DATA = "recipes.data"         # server → famiglia: {saved, recent, recentDays}
RECIPE_CARD = "recipe.card"
# Resoconto mensile (nutrizionista, personal trainer, tutor)
REPORTS_REQUEST = "reports.request"   # client → server
REPORT_GENERATE = "report.generate"   # client → server: {month?} (default: il mese scorso)
REPORTS_DATA = "reports.data"         # server → client: {reports: [{month, title, created, sections}]}
REPORT_CARD = "report.card"           # server → client: resoconto appena pronto, come card in chat           # server → client: ricetta proposta in chat, da mostrare come card                   # server → client: {messages: [{id, fromMe, text, agent, ts}]}
WORKOUT_SESSION = "workout.session"
PING = "ping"
PONG = "pong"
ACTION_CONFIRM = "action.confirm"
ACTION_CANCEL = "action.cancel"
GOOGLE_CONNECT = "google.connect"
GOOGLE_DISCONNECT = "google.disconnect"
GOOGLE_STATUS_REQUEST = "google.status.request"
BRIEFING_CONFIG = "briefing.config"
RECIPE_REQUEST = "recipe.request"
EXERCISE_REQUEST = "exercise.request"
DEVICE_LOCATION = "device.location"
SHOPPING_REQUEST = "shopping.request"
SHOPPING_UPDATE = "shopping.update"
TRIP_REQUEST = "trip.request"
PANTRY_REQUEST = "pantry.request"
PLAN_DELETE = "plan.delete"
STUDY_REQUEST = "study.request"
STUDY_UPDATE = "study.update"
PROJECTS_REQUEST = "projects.request"
PROJECTS_UPDATE = "projects.update"
RESEARCH_REQUEST = "research.request"      # app → server: elenco delle ricerche
INCOME_REQUEST = "income.request"          # app → server: seconda entrata (side_income.py)
LEADS_REQUEST = "leads.request"            # app → server: clienti potenziali (leads.py)
LEADS_UPDATE = "leads.update"              # app → server: {id, op: status|block|delete, status?}
THREADS_REQUEST = "threads.request"        # app → server: fili aperti («Riprendi», threads.py)
THREADS_UPDATE = "threads.update"          # app → server: {id, op: done|dismiss}
BUSINESS_REQUEST = "business.request"      # app → server: elenco dei piani di business (business_plans.py)
BUSINESS_GET = "business.get"              # app → server: {id} → business.item con il report in markdown
BUSINESS_UPDATE = "business.update"        # app → server: {op: delete|drive, id}
RESEARCH_GET = "research.get"              # app → server: {id} → research.item con il rapporto
RESEARCH_UPDATE = "research.update"        # app → server: {op: delete|save, id}
CHAT_FEEDBACK = "chat.feedback"            # app → server: {id, rating: 1|-1|0, comment?}
CHAT_FEEDBACK_RESULT = "chat.feedback.result"  # server → app: {id, rating, ok} — ok=false: risposta non valutabile
HEALTH_SYNC = "health.sync"              # app → server: riepiloghi giornalieri da Health Connect
PANTRY_UPDATE = "pantry.update"
PRODUCT_LOOKUP = "product.lookup"
TRIP_UPDATE = "trip.update"

# server → client
CHAT_REPLY = "chat.reply"
CHAT_TYPING = "chat.typing"
CHAT_ACK = "chat.ack"
PLAN_DATA = "plan.data"
CONCIERGE_CARDS = "concierge.cards"
ERROR = "error"
ACTION_PROPOSAL = "action.proposal"
ACTION_RESULT = "action.result"
GOOGLE_AUTH_URL = "google.auth_url"
GOOGLE_STATUS = "google.status"
RECIPE_DATA = "recipe.data"
PLAN_EMPTY = "plan.empty"
EXERCISE_DATA = "exercise.data"
SHOPPING_DATA = "shopping.data"
TRIP_DATA = "trip.data"
PANTRY_DATA = "pantry.data"
DEVICE_REGISTERED = "device.registered"
PLAN_DELETED = "plan.deleted"
STUDY_DATA = "study.data"
STUDY_SESSION = "study.session"   # server → client: sessione di ripasso {sessionId, mode, items, timeLimitS?}
STUDY_REPORT = "study.report"     # server → client: rapporto di fine ripasso {total, correct, grade, topics, weak}
STUDY_PDF = "study.pdf"           # server → client: PDF pronto {pathId, kind, solutions, topics, title}
                                  #   si scarica da GET /files/study/{pathId}.pdf?kind=…&solutions=…&topics=1,2
PROJECTS_DATA = "projects.data"
# costruzione di un modello 3D dell'Officina, in diretta: l'app mostra l'ologramma "in costruzione" e poi il modello
CAD_PROGRESS = "cad.progress"
# consumi dei modelli AI (contatore in alfred_agents/usage.py)
USAGE_REQUEST = "usage.request"   # client → server: {days?: 30, onlyMe?: false}
# autonomia (autonomy.py, triggers.py, review.py): autorizzazioni permanenti, registro, regole, lezioni
AUTONOMY_REQUEST = "autonomy.request"   # client → server: {}
AUTONOMY_DATA = "autonomy.data"         # server → client: {rules, log, triggers, triggerLog, lessons, review}
AUTONOMY_UNDO = "autonomy.undo"         # client → server: {logId}
AUTONOMY_RULE = "autonomy.rule"         # client → server: {id, enabled?: bool, delete?: true}
TRIGGER_UPDATE = "trigger.update"       # client → server: {id, enabled?: bool, delete?: true}
ROUTINE_UPDATE = "routine.update"       # client → server: {on: bool} proposte dalle abitudini (spento = dimentica)
LESSON_UPDATE = "lesson.update"         # client → server: {id, action: reject|forget} (approvare = card)
AUTONOMY_DONE = "autonomy.done"         # server → client: azione fatta da sola {logId, title, message, canUndo, url?}
AUTONOMY_RESULT = "autonomy.result"     # server → client: {ok, message}
USAGE_DATA = "usage.data"         # server → client: report (totali, per agente, per modello, per giorno)  # server → client: {stage: building|done|failed, projectId, projectTitle, name, title,
                               #   cadId?, version?, parts?, error?}
RESEARCH_LIST = "research.list"            # server → app: {researches: [...]}
INCOME_DATA = "income.data"                # server → app: {profile, ideas, months, verdict}
LEADS_LIST = "leads.list"                  # server → app: {leads: [...]}
THREADS_LIST = "threads.list"              # server → app: {threads: [{id, title, note, area, updated}]}
BUSINESS_LIST = "business.list"            # server → app: {plans: [...]}
BUSINESS_ITEM = "business.item"            # server → app: un piano, con il markdown completo
BUSINESS_CARD = "business.card"            # server → app: piano appena salvato, card in chat
RESEARCH_ITEM = "research.item"            # server → app: una ricerca (avanzamento, o completa con il rapporto)
RESEARCH_CARD = "research.card"            # server → app: ricerca finita, card in chat
PRODUCT_DATA = "product.data"

DOMAIN_LABEL = {"nutrition": "Nutrizionista", "training": "Personal Trainer", "concierge": "Concierge"}


def envelope(type_: str, payload: dict[str, Any] | None = None, id_: str | None = None) -> dict[str, Any]:
    return {"type": type_, "id": id_ or str(uuid.uuid4()), "ts": int(time.time() * 1000), "payload": payload or {}}


def error(message: str, code: str, domain: str | None = None) -> dict[str, Any]:
    p = {"message": message, "code": code}
    if domain:
        p["domain"] = domain
    return envelope(ERROR, p)
APP_UPDATE = "app.update"                  # server → app Android: {versionCode, versionName, sha256, size, notes, url}
GOALS_REQUEST = "goals.request"            # client → server: {}
GOALS_ACTION = "goals.action"              # client → server: {id, action: pause|resume|cancel|complete}
GOALS_DATA = "goals.data"                  # server → client: {goals: [...], enabled, message?}
# rubrica del telefono (contacts.py): la rubrica intera resta sul telefono
CONTACTS_LOOKUP = "contacts.lookup"        # server → app Android: {reqId, query}
CONTACTS_RESULT = "contacts.result"        # app → server: {reqId, matches: [{name, phones, emails}] | error: off|denied}
CONTACTS_SYNC = "contacts.sync"            # app → server: {birthdays: [{name, month, day, year?}]} oppure {clear: true}
# comandi al telefono (device_control.py): sveglie, timer, «Non disturbare»
DEVICE_COMMAND = "device.command"          # server → app Android: {reqId, cmd, args}
DEVICE_RESULT = "device.result"            # app → server: {reqId, ok, message, data}  (anche via POST /device/event)
DEVICE_SETTINGS = "device.settings"        # app → server: {dndMeetings: bool}
APP_NOTIFICATION = "app.notification"      # app → server: notifica di un'altra app già riconosciuta sul telefono
                                           # {kind: package|expense|message, …} (app_notifications.py)
PLACE_EVENT = "place.event"                # app → server: {placeId, transition: enter|exit} (places.py)
FOOD_CORRECTION = "food.correction"        # app → server: {wrong, right} (alfred_food/corrections.py)
