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
PROJECTS_DATA = "projects.data"
RESEARCH_LIST = "research.list"            # server → app: {researches: [...]}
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
