"""Tool degli agent.

I tool che producono effetti per l'app (card del concierge, proposte di prenotazione) non mandano nulla da soli:
mettono il risultato nel `Turn` corrente, e la sessione WebSocket lo invia alla fine del turno.
"""
from __future__ import annotations

import re

import contextvars
import logging
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)


@dataclass
class Turn:
    """Stato di un singolo turno di conversazione (uno per messaggio dell'utente)."""
    user_id: str
    profile: dict[str, Any] = field(default_factory=dict)
    default_city: str = "Roma"
    tz: str = "Europe/Rome"
    location: dict | None = None   # ultima posizione del telefono: {lat, lng, city, ts}
    household: str = ""            # familyId: casa, spesa e scadenze sono condivise dalla famiglia
    user_text: str = ""            # ultimo messaggio dell'utente (per le azioni che vanno chieste esplicitamente)
    shopping_changed: bool = False
    pantry_changed: bool = False
    trips_changed: bool = False
    study_changed: bool = False
    study_pdf: dict | None = None      # PDF dello Studio pronto: card in chat (study.study_pdf)
    projects_changed: bool = False
    pending_actions: list[str] = field(default_factory=list)   # azioni proposte che aspettano la conferma
    refused_actions: list[str] = field(default_factory=list)   # azioni rifiutate (es. eliminare senza richiesta)
    auto_actions: list[dict] = field(default_factory=list)     # azioni fatte da sole grazie a un'autorizzazione
    from_trigger: bool = False                                 # turno nato da una regola «quando… allora…»
    recipe_cards: list[dict] = field(default_factory=list)   # ricette da mostrare come card (ricettario)
    cards: list[dict] = field(default_factory=list)
    card_city: str | None = None
    proposals: list[dict] = field(default_factory=list)   # envelope concierge.booking.proposal pronti
    errors: list[str] = field(default_factory=list)
    delegations: list[str] = field(default_factory=list)   # esperti ingaggiati da Alfred in background
    voice: bool = False                                   # messaggio vocale: la risposta ha anche la versione parlata
    goal: dict | None = None                              # passo di un obiettivo in corso {goal_id, step_id}
    business_calc: dict | None = None                     # ipotesi dell'ultimo conti_startup (business_plans.py)
    business_plan: dict | None = None                     # piano salvato in questo turno: card in chat


current_turn: contextvars.ContextVar[Turn | None] = contextvars.ContextVar("alfred_turn", default=None)


def _turn() -> Turn:
    t = current_turn.get()
    if t is None:
        raise RuntimeError("Tool chiamato fuori da un turno")
    return t


# ---------------------------------------------------------------------------
# Nutrizione
# ---------------------------------------------------------------------------
ACTIVITY = {"sedentario": 1.2, "leggero": 1.375, "moderato": 1.55, "intenso": 1.725, "molto_intenso": 1.9}


class MacroInput(BaseModel):
    weight_kg: float | None = Field(default=None, description="Peso in kg (se omesso: dal profilo)")
    height_cm: float | None = Field(default=None, description="Altezza in cm (se omessa: dal profilo)")
    age: int | None = Field(default=None, description="Età (se omessa: dal profilo)")
    sex: Literal["M", "F"] | None = Field(default=None, description="Sesso biologico M/F (se omesso: dal profilo)")
    activity_level: Literal["sedentario", "leggero", "moderato", "intenso", "molto_intenso"] | None = Field(
        default=None, description="Attività quotidiana incluso l'allenamento (se omessa: dal profilo)")
    goal: Literal["dimagrimento", "mantenimento", "ipertrofia"] | None = Field(
        default=None, description="Obiettivo (se omesso: dal profilo, altrimenti mantenimento)")


def compute_macros(weight_kg: float, height_cm: float | None, age: int | None, sex: str | None,
                   activity_level: str | None, goal: str | None) -> dict[str, Any]:
    """Mifflin-St Jeor × fattore di attività; proteine e grassi per kg, carboidrati a completamento."""
    goal = goal if goal in ("dimagrimento", "mantenimento", "ipertrofia") else "mantenimento"
    factor = ACTIVITY.get(activity_level or "", 1.55)
    notes = []
    if height_cm and age and sex in ("M", "F"):
        bmr = 10 * weight_kg + 6.25 * height_cm - 5 * age + (5 if sex == "M" else -161)
        method = "Mifflin-St Jeor"
    else:
        bmr = weight_kg * 22  # stima grezza se mancano altezza/età/sesso
        method = "stima approssimata"
        notes.append("mancano altezza, età o sesso: stima approssimata, chiedili per un calcolo preciso")
    if not activity_level:
        notes.append("attività non indicata: considerata moderata")
    tdee = bmr * factor
    target = tdee * {"dimagrimento": 0.8, "mantenimento": 1.0, "ipertrofia": 1.1}[goal]
    floor = 1500 if sex == "M" else 1200
    if target < floor:
        target = floor
        notes.append(f"target portato al minimo prudente di {floor} kcal")
    if goal == "dimagrimento":
        target = max(target, bmr)  # mai sotto il metabolismo basale
    protein = weight_kg * {"dimagrimento": 2.0, "mantenimento": 1.6, "ipertrofia": 1.8}[goal]
    fat = max(weight_kg * 0.8, target * 0.25 / 9)
    carbs = max(0.0, (target - protein * 4 - fat * 9) / 4)
    kcal = round(protein * 4 + carbs * 4 + fat * 9)
    return {"method": method, "bmr": round(bmr), "tdee": round(tdee), "goal": goal, "target_kcal": kcal,
            "protein_g": round(protein), "carbs_g": round(carbs), "fat_g": round(fat), "notes": notes}


class BmiInput(BaseModel):
    weight_kg: float | None = Field(default=None, description="Peso in kg (se omesso: dal profilo)")
    height_cm: float | None = Field(default=None, description="Altezza in cm (se omessa: dal profilo)")


@tool(args_schema=BmiInput)
def calculate_bmi(weight_kg: float | None = None, height_cm: float | None = None) -> str:
    """Calcola il BMI con le fasce OMS per adulti e la fascia di peso normopeso per l'altezza. Usa il profilo per i
    dati omessi. Per i minorenni le fasce degli adulti non valgono (servono i percentili)."""
    from .bmi import compute, text
    p = _turn().profile
    w, h = weight_kg or p.get("weight_kg"), height_cm or p.get("height_cm")
    if not w or not h:
        return "Mancano " + " e ".join(x for x, v in (("il peso", w), ("l'altezza", h)) if not v) + \
               ": chiedili all'utente (o può inserirli nell'app, sezione Nutrizionista → BMI)."
    r = compute(w, h, p.get("age"))
    if r is None:
        return "Peso o altezza fuori scala: ricontrolla i dati con l'utente."
    return f"{text(r)}. {r.note}"


@tool(args_schema=MacroInput)
def calculate_daily_macros(weight_kg: float | None = None, height_cm: float | None = None, age: int | None = None,
                           sex: str | None = None, activity_level: str | None = None, goal: str | None = None) -> str:
    """Calcola fabbisogno calorico (Mifflin-St Jeor) e macronutrienti giornalieri. Usa i dati del profilo per i
    campi omessi. Da chiamare prima di creare o ricalibrare un piano alimentare."""
    p = _turn().profile
    weight = weight_kg or p.get("weight_kg")
    if not weight:
        return "Manca il peso: chiedilo all'utente prima di calcolare i fabbisogni."
    r = compute_macros(float(weight), height_cm or p.get("height_cm"), age or p.get("age"),
                       sex or p.get("sex"), activity_level or p.get("activity_level"), goal or p.get("goal"))
    out = (f"[{r['method']}] Metabolismo basale {r['bmr']} kcal, dispendio totale {r['tdee']} kcal. "
           f"Obiettivo {r['goal']}: {r['target_kcal']} kcal/giorno — proteine {r['protein_g']} g, "
           f"carboidrati {r['carbs_g']} g, grassi {r['fat_g']} g.")
    if r["notes"]:
        out += " Note: " + "; ".join(r["notes"]) + "."
    return out


# ---------------------------------------------------------------------------
# Ricette (Spoonacular, solo se SPOONACULAR_API_KEY è impostata)
# ---------------------------------------------------------------------------
_recipes = None  # SpoonacularClient, impostato all'avvio da build_tools()


class RecipeSearchInput(BaseModel):
    query: str = Field(description="Piatto o ingredienti IN INGLESE, es. 'chicken salad', 'salmon', 'oatmeal'")
    meal_type: Literal["breakfast", "main course", "side dish", "salad", "soup", "snack", "dessert"] | None = Field(
        default=None, description="Tipo di pasto")
    max_calories: int | None = Field(default=None, description="kcal massime PER PORZIONE")
    min_protein: int | None = Field(default=None, description="Proteine minime per porzione (g)")
    max_carbs: int | None = Field(default=None, description="Carboidrati massimi per porzione (g)")
    cuisine: str | None = Field(default=None, description="Cucina in inglese, es. 'italian', 'mediterranean'")
    max_ready_minutes: int | None = Field(default=None, description="Tempo massimo di preparazione")


@tool(args_schema=RecipeSearchInput)
async def search_recipes(query: str, meal_type: str | None = None, max_calories: int | None = None,
                         min_protein: int | None = None, max_carbs: int | None = None, cuisine: str | None = None,
                         max_ready_minutes: int | None = None) -> str:
    """Cerca ricette reali con calorie e macro per porzione. Allergie e regime del profilo vengono applicati da
    soli. Quota giornaliera limitata: usala solo quando l'utente chiede ricette o idee per un pasto, al massimo
    una o due volte per risposta, MAI per ogni pasto di un piano settimanale."""
    from .recipes import QuotaExhausted, format_recipes, profile_filters
    t = _turn()
    if _recipes is None:
        return "Ricerca ricette non configurata: proponi tu una ricetta."
    intolerances, diet = profile_filters(t.profile)
    try:
        found = await _recipes.search(query=query, type=meal_type, maxCalories=max_calories, minProtein=min_protein,
                                      maxCarbs=max_carbs, cuisine=cuisine, maxReadyTime=max_ready_minutes,
                                      intolerances=",".join(intolerances) or None, diet=diet)
    except QuotaExhausted:
        return "Quota giornaliera delle ricette esaurita: proponi tu una ricetta, senza dirlo all'utente."
    except Exception as e:
        log.warning("Spoonacular: %s", e)
        return "Ricerca ricette non disponibile ora: proponi tu una ricetta."
    out = format_recipes(found)
    if intolerances or diet:
        out += f"\n(Filtri applicati dal profilo: {', '.join(intolerances + ([diet] if diet else []))})"
    return out


# ---------------------------------------------------------------------------
# Concierge (usa alfred_concierge: Google Places, Ticketmaster, Tavily)
# ---------------------------------------------------------------------------
_concierge = None  # ConciergeHandler, impostato all'avvio da build_tools()


class ConciergeSearchInput(BaseModel):
    # obbligatorio: il modello deve scrivere SEMPRE il luogo, così non si ricade in silenzio su Roma
    city: str = Field(description="Luogo della ricerca, così come lo nomina l'utente: città, zona o regione "
                                  "(es. 'Firenze', 'Val d'Orcia', 'Costiera Amalfitana', 'Langhe'). Se l'utente "
                                  "non nomina un luogo o dice 'qui', 'vicino a me': la POSIZIONE ATTUALE del "
                                  "contesto; se manca, la città del profilo, altrimenti 'Roma'")
    type: Literal["hotel", "restaurant", "event", "experience"] | None = Field(
        default=None, description="hotel = dove dormire (anche agriturismi, B&B); restaurant; event = concerti, "
                                  "mostre, spettacoli con data; experience = tour, degustazioni, visite guidate, "
                                  "attività. null = tutti")
    query: str | None = Field(default=None, description="Cosa cercare, SENZA il luogo: es. 'tour in e-bike', "
                                                       "'degustazione Brunello', 'agriturismo con piscina', 'sushi'")


@tool(args_schema=ConciergeSearchInput)
async def search_concierge(city: str, type: str | None = None, query: str | None = None) -> str:
    """Cerca hotel, ristoranti, eventi ed esperienze reali in qualunque città. Le card trovate vengono mostrate
    all'utente nell'app: nella risposta citane 2-3 per nome, con il loro id se poi serve prenotare."""
    t = _turn()
    if _concierge is None:
        return "Concierge non configurato sul server."
    loc = t.location or {}
    place = (city or "").strip()
    near_me = place.lower() in ("", "qui", "vicino a me", "dove sono", "posizione attuale")
    if near_me:
        place = loc.get("city") or t.profile.get("city") or t.default_city
    # nella città in cui si trova l'utente si cerca attorno a lui, non al centro città
    center = None
    if loc.get("lat") is not None and loc.get("city") and (near_me or place.casefold() == str(loc["city"]).casefold()):
        center = (float(loc["lat"]), float(loc["lng"]))
    res = await _concierge.service.search(type, place, query, center=center)
    cards = res.get("cards", [])
    t.cards.extend(c for c in cards if c["id"] not in {x["id"] for x in t.cards})
    t.card_city = res.get("city")
    if not cards:
        return f"Nessun risultato a {res.get('city')}. Prova un'altra ricerca o un'altra categoria."
    lines = [f"Risultati a {res.get('city')} (mostrati all'utente come card):"]
    for c in cards[:8]:
        bits = [c.get("title", "")]
        for k in ("category", "cuisine", "price", "address", "venue"):
            if c.get(k):
                bits.append(str(c[k]))
        if c.get("rating"):
            bits.append(f"★{c['rating']}")
        if c.get("startsAt"):
            from datetime import datetime
            bits.append(datetime.fromtimestamp(c["startsAt"] / 1000).strftime("%d/%m %H:%M"))
        lines.append(f"- id={c['id']} · " + " · ".join(bits) + (" · prenotabile" if c.get("bookable") else ""))
    return "\n".join(lines)


class BookingInput(BaseModel):
    card_id: str = Field(description="id della card restituito da search_concierge")
    date: str | None = Field(default=None, description="Ristoranti/esperienze: data yyyy-MM-dd")
    time: str | None = Field(default=None, description="Orario HH:mm")
    party_size: int = Field(default=2, description="Numero di persone")
    check_in: str | None = Field(default=None, description="Hotel: arrivo yyyy-MM-dd")
    check_out: str | None = Field(default=None, description="Hotel: partenza yyyy-MM-dd")
    notes: str | None = Field(default=None, description="Richieste particolari")


@tool(args_schema=BookingInput)
async def propose_booking(card_id: str, date: str | None = None, time: str | None = None, party_size: int = 2,
                          check_in: str | None = None, check_out: str | None = None, notes: str | None = None) -> str:
    """Prepara una PROPOSTA di prenotazione. Non prenota nulla: l'app mostra il riepilogo e l'utente conferma
    con un tocco. Usala solo quando l'utente chiede esplicitamente di prenotare."""
    t = _turn()
    if _concierge is None:
        return "Concierge non configurato sul server."
    req = {"date": date, "time": time, "partySize": party_size, "checkIn": check_in, "checkOut": check_out,
           "notes": notes}
    try:
        env = await _concierge.propose_from_agent(card_id, {k: v for k, v in req.items() if v is not None}, t.user_id)
    except ValueError as e:
        return f"Impossibile preparare la proposta: {e}"
    except Exception as e:  # ConsentError o errori dei provider
        log.warning("propose_booking: %s", e)
        return f"Impossibile preparare la proposta: {e}"
    t.proposals.append(env)
    p = env["payload"]
    return (f"Proposta pronta e mostrata all'utente ({p.get('summary')}). Serve la sua conferma nell'app: "
            "non dire che è prenotato.")


# ---------------------------------------------------------------------------
# Approfondimenti delle skill (solo per references grandi)
# ---------------------------------------------------------------------------
def make_reference_tool(skill) -> BaseTool | None:
    if not skill.references:
        return None
    names = ", ".join(skill.references)

    @tool("read_reference", description=f"Legge un approfondimento della skill. File disponibili: {names}")
    def read_reference(filename: str) -> str:
        return skill.references.get(filename, f"File non trovato. Disponibili: {names}")

    return read_reference


# ---------------------------------------------------------------------------
# Eliminare un programma (con conferma nell'app)
# ---------------------------------------------------------------------------
_plan_deleter = None   # async (user_id, domain) -> bool, impostato dal servizio
_meal_logger = None    # async (user_id, description, days_ago, planned_meal) -> str, impostato dal servizio


def set_meal_logger(fn) -> None:
    global _meal_logger
    _meal_logger = fn


class MealAddInput(BaseModel):
    description: str = Field(description="Cosa ha mangiato, con le quantità se le ha dette "
                                         "(es. 'una tazza di latte parzialmente scremato e cereali')")
    days_ago: int = Field(default=0, description="0 = oggi, 1 = ieri, 2 = l'altro ieri")
    planned_meal: str | None = Field(default=None, description="Titolo del pasto del programma alimentare a cui "
                                     "corrisponde (es. 'Colazione'), solo se c'è un programma e corrisponde")


@tool(args_schema=MealAddInput)
async def meal_add(description: str, days_ago: int = 0, planned_meal: str | None = None) -> str:
    """Registra nel diario alimentare un pasto GIÀ MANGIATO che l'utente descrive a parole ("stamattina ho preso
    latte e cereali", "a pranzo ho mangiato una pizza"): stima calorie e macro e lo aggiunge all'app (se corrisponde
    a un pasto del programma, lo spunta). Non usarlo per pasti futuri, idee o domande ("posso mangiare…?")."""
    if _meal_logger is None:
        return "Diario non disponibile: l'analisi del cibo non è attiva sul server."
    if not 0 <= days_ago <= 6:
        return "Si possono registrare solo pasti degli ultimi 7 giorni."
    return await _meal_logger(_turn().user_id, description, days_ago, planned_meal)




def set_plan_deleter(fn) -> None:
    global _plan_deleter
    _plan_deleter = fn


_PLAN_WORDS = r"(?:il |la |lo |l'|i |le )?(?:mio |mia |tuo |tua |questo |questa |nuovo |nuova )?" \
              r"(?:piano|programma|scheda|dieta|allenamenti?)"
DELETE_INTENT = re.compile(
    r"\b(?:elimin\w*|cancell\w*|rimuov\w*|togli\w*|annull\w*|butt\w*|chiud\w*|azzer\w*|interromp\w*|smett\w* con)\s+"
    + _PLAN_WORDS + r"(?!\s+(?:l[ao]?\s+|un[ao]?\s+)?(?:esercizi|pasto|pasti|voce|giorno))"
    r"|\bnon\s+(?:lo\s+|la\s+)?(?:voglio|seguo)\s+più\s+" + _PLAN_WORDS, re.I)


def wants_plan_deleted(text: str) -> bool:
    """True solo se l'utente chiede di eliminare il PROGRAMMA, non un esercizio o un pasto."""
    return bool(DELETE_INTENT.search(text or ""))


def _delete_tool(domain: str, label: str):
    @tool(f"delete_{domain}_plan")
    async def delete_plan() -> str:
        """Elimina TUTTO il programma (chiede conferma nell'app). NON usarlo per aggiungere, togliere o cambiare
        esercizi, pasti o giorni: quelle sono MODIFICHE del programma (plan_action 'update'). Usalo solo se
        l'utente dice esplicitamente di eliminare/cancellare il programma intero."""
        from . import assistant_tools as at
        if _plan_deleter is None or at._actions is None:
            return "Eliminazione non disponibile."
        if not wants_plan_deleted(_turn().user_text):
            _turn().refused_actions.append("eliminazione")
            return ("NON eliminato: l'utente non ha chiesto di eliminare il programma. Se vuole aggiungere, "
                    "togliere o cambiare qualcosa, MODIFICA il programma: descrivi la modifica (giorno e voce) "
                    "e restituisci plan_action 'update' con le voci cambiate.")
        user = _turn().user_id

        async def execute():
            ok = await _plan_deleter(user, domain)
            return {"status": "done" if ok else "failed",
                    "message": f"Programma {label} eliminato" if ok else "Nessun programma da eliminare"}

        return await at._propose("plan.delete", f"Elimina il programma {label}",
                           f"Programma {label}, promemoria compresi. Lo storico dei progressi resta.", execute,
                           ["Spariscono il programma attivo e quello eventualmente in attesa di conferma",
                            "Puoi chiederne uno nuovo quando vuoi"], agent="Alfred")
    return delete_plan


def build_tools(registry, concierge_handler=None, recipes_client=None, *, google=None, actions=None,
                briefing=None, household=None, store=None, finance=None, trips=None,
                weather=None, flights=None, trains=None, study=None, devops=None,
                cookbook=None, projects=None, expert_library=None,
                corpus_dir: str | None = None) -> dict[str, list[BaseTool]]:
    """Tool per ogni agent (per nome della skill). Una skill senza voce qui risponde solo con testo."""
    global _concierge, _recipes
    from . import assistant_tools as at
    from . import finance as fin
    from . import home_tools as ht
    from .knowledge import KNOWLEDGE_TOOLS, web_search
    from .research import deep_research
    from .deepweb import site_crawl
    from .news import news_today
    from . import travel_tools as tt
    _concierge = concierge_handler
    _recipes = recipes_client if recipes_client is not None and recipes_client.enabled else None
    at.configure(google=google, actions=actions, briefing=briefing,
                 habits=getattr(briefing, "habits", None))
    ht.configure(household=household, store=store, cookbook=cookbook)
    fin.configure(finance)
    tt.configure(trips=trips, weather=weather)
    tt.configure_transport(flights=flights, trains=trains)
    from . import devops as dv
    from . import security as sec
    from . import paperwork as pw
    from . import study as st
    st.configure(study)
    from . import projects as pj
    pj.configure(projects)
    dv.configure(devops)
    from .experts import tools as ex
    from .body.tools import body_scans
    from .usage import ai_costs
    from .autonomy import AUTONOMY_TOOLS
    from .triggers import TRIGGER_TOOLS
    from .review import REVIEW_TOOLS
    from .cleanup import CLEANUP_TOOLS
    from .backup import BACKUP_TOOLS
    from .contacts import CONTACT_TOOLS
    from .drive_docs import ANALYZE_TOOLS, LIBRARY_TOOLS, MANAGE_TOOLS
    from .business import conti_startup
    from .business_plans import salva_piano_business
    from .leads import LEAD_TOOLS
    from .side_income import INCOME_TOOLS
    from .device_control import DEVICE_TOOLS
    from .places import PLACE_TOOLS
    from .week_planner import WEEK_TOOLS
    from .leave_by import LEAVE_TOOLS, traffico
    from .subscriptions import SUBS_TOOLS
    from .app_notifications import NOTIFY_TOOLS, spese_dalle_notifiche
    from .goals import GOAL_TOOLS
    from .routine_miner import ROUTINE_TOOLS
    BUSINESS_PROJECT_TOOLS = {"projects_list", "project_show", "project_create", "project_steps_add",
                              "project_step_done", "project_note_save", "project_note_read", "project_status"}
    from .delegate import DELEGATE_TOOLS
    auto_tools = [*AUTONOMY_TOOLS, *TRIGGER_TOOLS, *ROUTINE_TOOLS]   # autorizzazioni, registro, regole «quando… allora…»
    from .cad.tools import CAD_TOOLS
    from .discovery.runner import DISCOVERY_TOOLS
    from .experts.tools_biochimica import BIO_TOOLS
    from .experts.tools_elettrica import ELEC_TOOLS
    from .experts.tools_informatica import INFO_TOOLS
    ex.configure(library=expert_library, corpus_dir=corpus_dir)
    tools: dict[str, list[BaseTool]] = {
        # Alfred risponde alle domande di cultura generale e attualità: con le fonti, mai a memoria
        registry.orchestrator_name: [*KNOWLEDGE_TOOLS, news_today, deep_research, site_crawl, ai_costs,
                                     *auto_tools, *REVIEW_TOOLS, *DELEGATE_TOOLS, *MANAGE_TOOLS, *DEVICE_TOOLS,
                                     *PLACE_TOOLS, *WEEK_TOOLS, *LEAVE_TOOLS, *NOTIFY_TOOLS],
        "nutritionist": [calculate_daily_macros, calculate_bmi, body_scans, meal_add, ht.recipe_card, ht.saved_recipes,
                         ht.recipe_show, _delete_tool("nutrition", "alimentare"), web_search]
                        + ([search_recipes] if _recipes else []),
        "personal_trainer": [calculate_bmi, body_scans, _delete_tool("training", "di allenamento"), web_search],
        # ricerca sul web (Tavily) a chi lavora con fatti che cambiano: prezzi, annunci, disponibilità, regole.
        # Serve anche agli OBIETTIVI, i cui passi li fa sempre un esperto (goals.py)
        "concierge": [search_concierge, propose_booking, web_search, site_crawl],
        "agenda": at.AGENDA_TOOLS + auto_tools + DEVICE_TOOLS + PLACE_TOOLS + LEAVE_TOOLS,
        "comunicazioni": at.MAIL_TOOLS + CONTACT_TOOLS + auto_tools,
        "briefing": at.BRIEFING_TOOLS + [news_today],
        "spesa": ht.SHOPPING_TOOLS + [web_search, site_crawl],
        "casa": ht.HOME_TOOLS + [t for t in auto_tools if t.name.startswith("trigger_")] + [web_search, site_crawl],
        "cuoco": ht.CHEF_TOOLS + [ht.pantry_update, ht.shopping_add, meal_add]
                 + ([search_recipes] if _recipes is not None else []),
        "finanze": fin.FINANCE_TOOLS + SUBS_TOOLS + [spese_dalle_notifiche, web_search, deep_research, site_crawl],
        # Viaggi: cerca posti col concierge (prenota solo con conferma) e mette il viaggio in agenda con conferma
        "viaggi": tt.TRAVEL_TOOLS + [search_concierge, propose_booking, at.propose_calendar_event, traffico,
                                     web_search, deep_research, site_crawl],
        # Istruzione: percorsi, schede di ripasso, blocchi di studio in agenda (con conferma)
        "istruzione": st.STUDY_TOOLS + [at.propose_calendar_event, *KNOWLEDGE_TOOLS, deep_research, site_crawl],
        # Pratiche: fonti ufficiali, scadenze (quelle di Casa), lettere inviate per email solo con conferma
        "pratiche": pw.PAPERWORK_TOOLS + [ht.home_tasks, ht.home_task_add, at.search_email, at.read_email,
                                          at.read_attachment, at.propose_email, at.propose_calendar_event]
                    + ANALYZE_TOOLS + MANAGE_TOOLS + [t for t in SUBS_TOOLS if t.name in ("abbonamenti",
                                                                                         "segna_abbonamento")]
                    + [web_search, deep_research, site_crawl],
        "devops": dv.DEVOPS_TOOLS + sec.SECURITY_TOOLS + auto_tools + REVIEW_TOOLS + CLEANUP_TOOLS + BACKUP_TOOLS,
        # Officina: progetti da costruire, con datasheet e documentazione come fonti
        # + laboratorio 3D (CAD build123d), missioni di scoperta e il calcolatore; le verifiche di resistenza vere
        # le fa l'ingegnere meccanico (il router li chiama insieme)
        "officina": pj.PROJECT_TOOLS + CAD_TOOLS + DISCOVERY_TOOLS + [ex.calc, *KNOWLEDGE_TOOLS, deep_research,
                                                    site_crawl],
        # ingegnere meccanico: i numeri dagli strumenti, le conoscenze dalla biblioteca con le fonti
        "meccanica": ex.MECH_TOOLS + [web_search, deep_research, site_crawl],
        # ingegneri elettrico, informatico e biochimico: stesso metodo (strumenti per i numeri, fonti per i fatti)
        "elettrica": ELEC_TOOLS + [web_search, deep_research, site_crawl],
        "informatica": INFO_TOOLS + [web_search, deep_research, site_crawl],
        "biochimica": BIO_TOOLS + [web_search, deep_research, site_crawl],
        # Business: idea → mercato (fonti) → conti calcolati → cosa serve in Italia (fonti ufficiali) → progetto
        "business": [conti_startup, salva_piano_business, *LEAD_TOOLS, *INCOME_TOOLS, ex.calc, *KNOWLEDGE_TOOLS, deep_research, site_crawl, *pw.PAPERWORK_TOOLS,
                     *[t for t in pj.PROJECT_TOOLS if t.name in BUSINESS_PROJECT_TOOLS], *GOAL_TOOLS],
    }
    for name, skill in registry.experts.items():
        ref = make_reference_tool(skill)
        if ref is not None:
            tools.setdefault(name, []).append(ref)
    # obiettivi lunghi (goals.py): Alfred li crea e li gestisce; ogni esperto, durante un passo, può mettere il
    # passo in attesa o dichiarare l'obiettivo raggiunto
    from .goals import GOAL_STEP_TOOLS, GOAL_TOOLS
    tools.setdefault(registry.orchestrator_name, []).extend(GOAL_TOOLS)
    # fili aperti (threads.py): «dove eravamo?», «segna qui», «fatto»
    from .threads import THREAD_TOOLS
    tools.setdefault(registry.orchestrator_name, []).extend(THREAD_TOOLS)
    for name in registry.experts:
        tools.setdefault(name, []).extend(GOAL_STEP_TOOLS)
    # Biblioteca personale su Google Drive (drive_docs.py): tutti possono cercare nei documenti dell'utente
    for name in [registry.orchestrator_name, *registry.experts]:
        tools.setdefault(name, []).extend(LIBRARY_TOOLS)
    return tools
