"""Tool degli agent Spesa e Casa. Modificano solo dati di Alfred (liste, scadenze): sono azioni reversibili,
quindi non serve la conferma nell'app. Le modifiche alla lista della spesa vengono inviate ai telefoni
di tutta la famiglia alla fine del turno (Turn.shopping_changed)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .household import RECURRENCE_IT, fmt_qty
from .tools import _turn

_household = None   # Household
_store = None       # Store (per il programma alimentare attivo)


_cookbook = None   # Cookbook (ricettario di famiglia)


def configure(household=None, store=None, cookbook=None) -> None:
    global _household, _store, _cookbook
    _household, _store = household, store
    if cookbook is not None:
        _cookbook = cookbook


def _today() -> date:
    return datetime.now(ZoneInfo(_turn().tz)).date()


def _hh() -> str:
    return _turn().household


# ===========================================================================
# Spesa e dispensa
# ===========================================================================
class ShopItem(BaseModel):
    name: str = Field(description="Articolo in italiano, al singolare o come si compra (es. 'Latte di soia')")
    qty: float | None = Field(default=None, description="Quantità, se nota")
    unit: Literal["g", "kg", "ml", "l", "pz"] | None = Field(default=None, description="Unità della quantità")


class ShopAddInput(BaseModel):
    items: list[ShopItem]


@tool
async def shopping_list() -> str:
    """Mostra la lista della spesa della famiglia, divisa per reparto."""
    if _household is None:
        return "Lista della spesa non disponibile."
    items = await _household.shopping(_hh())
    if not items:
        return "La lista della spesa è vuota."
    lines, cat = [], None
    for it in items:
        if it["checked"]:
            continue
        if it["category"] != cat:
            cat = it["category"]
            lines.append(f"{cat}:")
        lines.append(f"  - {it['name']}" + (f" ({it['label']})" if it["label"] else ""))
    done = sum(1 for it in items if it["checked"])
    return "\n".join(lines or ["Tutto già preso."]) + (f"\n({done} articoli già presi)" if done else "")


@tool(args_schema=ShopAddInput)
async def shopping_add(items: list[ShopItem]) -> str:
    """Aggiunge articoli alla lista della spesa (se ci sono già, somma le quantità)."""
    if _household is None:
        return "Lista della spesa non disponibile."
    t = _turn()
    data = [i.model_dump() if hasattr(i, "model_dump") else dict(i) for i in items]
    n = await _household.shopping_add(_hh(), data, by=t.user_id)
    t.shopping_changed = True
    return f"Fatto: {len(data)} articoli in lista ({n} nuovi). L'app della famiglia è aggiornata."


@tool
async def shopping_remove(names: list[str]) -> str:
    """Toglie articoli dalla lista della spesa (per nome, anche parziale)."""
    if _household is None:
        return "Lista della spesa non disponibile."
    n = await _household.shopping_remove(_hh(), names=names)
    _turn().shopping_changed = True
    return f"Tolti {n} articoli." if n else "Nessun articolo con quel nome in lista."


@tool
async def shopping_from_plan(days: int = 7) -> str:
    """Aggiunge alla lista della spesa gli ingredienti dei pasti del programma alimentare ATTIVO per i prossimi
    `days` giorni (da oggi o dall'inizio del programma), togliendo quello che c'è già in dispensa."""
    if _household is None or _store is None:
        return "Lista della spesa non disponibile."
    t = _turn()
    plan = await _store.current_plan(t.user_id, "nutrition", "active")
    if not plan:
        return "Non c'è un programma alimentare attivo: prima va creato e confermato con la Nutrizionista."
    start = _today()
    if plan["app"].get("startDate") and plan["app"]["startDate"] > start.isoformat():
        start = date.fromisoformat(plan["app"]["startDate"])
    res = await _household.shopping_from_plan(_hh(), plan["app"], start, days, by=t.user_id)
    t.shopping_changed = True
    if not res["items"]:
        return "Per quei giorni c'è già tutto in dispensa (o i pasti non indicano gli alimenti)."
    sample = ", ".join(f"{i['name']} {fmt_qty(i['qty'], i['unit'])}".strip() for i in res["items"][:12])
    end = start + timedelta(days=days - 1)
    return (f"Aggiunti alla lista gli ingredienti dal {start:%d/%m} al {end:%d/%m}: {len(res['items'])} articoli "
            f"({sample}{'…' if len(res['items']) > 12 else ''}).")


@tool
async def pantry_view() -> str:
    """Mostra cosa c'è in dispensa/frigo (con le scadenze, se indicate)."""
    if _household is None:
        return "Dispensa non disponibile."
    items = await _household.pantry(_hh())
    if not items:
        return "La dispensa è vuota (o non è ancora stata compilata)."
    return "In dispensa:\n" + "\n".join(
        f"- {p['name']}" + (f" ({p['label']})" if p["label"] else "") + (f", scade il {p['expires']}" + (" (stimata)" if p.get("estimated") else "") if p["expires"] else "")
        for p in items)


class PantryInput(BaseModel):
    items: list[ShopItem]
    mode: Literal["add", "set", "remove"] = Field(default="add", description="add = aggiungi/comprato; set = c'è "
                                                  "esattamente questa quantità; remove = finito/usato")
    expires: str | None = Field(default=None, description="Scadenza yyyy-MM-dd (vale per tutti gli articoli)")


@tool(args_schema=PantryInput)
async def pantry_update(items: list[ShopItem], mode: str = "add", expires: str | None = None) -> str:
    """Aggiorna la dispensa: cosa è stato comprato, cosa c'è, cosa è finito."""
    if _household is None:
        return "Dispensa non disponibile."
    data = [{**(i.model_dump() if hasattr(i, "model_dump") else dict(i)), "expires": expires} for i in items]
    await _household.pantry_set(_hh(), data, mode)
    _turn().pantry_changed = True
    return "Dispensa aggiornata."


# ===========================================================================
# Cuoco: ricette con quello che c'è in dispensa (solo senza dieta in corso)
# ===========================================================================
def _plan_meals(plan_app: dict, now: datetime) -> list[dict]:
    """Prossimi pasti del programma: quelli di oggi non ancora passati, altrimenti quelli di domani."""
    from .plans import DAYS
    by_day = {d.get("day"): d for d in plan_app.get("days", [])}
    for offset in (0, 1):
        d = now.date() + timedelta(days=offset)
        if plan_app.get("startDate") and d.isoformat() < plan_app["startDate"]:
            continue
        items = (by_day.get(DAYS[d.weekday()]) or {}).get("items", [])
        if offset == 0:
            items = [i for i in items if not i.get("time") or i["time"] >= now.strftime("%H:%M")]
        if items:
            return [{**i, "when": "oggi" if offset == 0 else "domani"} for i in items]
    return []


@tool
async def pantry_for_recipes() -> str:
    """Da chiamare PRIMA di proporre ricette: dice se c'è un programma alimentare attivo (in quel caso niente ricette
    libere: si segue il piano) e altrimenti elenca la dispensa, con gli alimenti in scadenza per primi."""
    from .household import parse_ingredients
    if _household is None:
        return "Dispensa non disponibile."
    t = _turn()
    pantry = await _household.pantry(_hh())
    have = {p["name"].lower() for p in pantry}
    plan = await _store.current_plan(t.user_id, "nutrition", "active") if _store is not None else None
    future_note = None
    start = (plan or {}).get("app", {}).get("startDate")
    if plan and start and start > _today().isoformat():
        # confermato ma non ancora iniziato: fino ad allora non è una dieta in corso
        future_note = (f"Il programma alimentare è confermato ma inizia il {start}: fino ad allora NON è una dieta "
                       "in corso, quindi le ricette libere vanno bene (se possibile già in linea con il programma).")
        plan = None
    if plan:
        now = datetime.now(ZoneInfo(t.tz))
        meals = _plan_meals(plan["app"], now)[:3]
        lines = ["DIETA IN CORSO: non proporre ricette libere. Ricorda il prossimo pasto del programma e, se serve, "
                 "spiega come prepararlo con ciò che c'è; gli ingredienti mancanti si possono aggiungere alla spesa."]
        for m in meals:
            missing = [i["name"] for i in parse_ingredients(m.get("detail"))
                       if not any(i["name"].lower() in h or h in i["name"].lower() for h in have)]
            lines.append(f"- {m['when']} {m.get('time') or ''} {m['title']}: {m.get('detail') or ''}"
                         + (f" (kcal {m['kcal']})" if m.get("kcal") else "")
                         + (f" · MANCA in dispensa: {', '.join(missing)}" if missing and pantry else ""))
        if not pantry:
            lines.append("La dispensa non è compilata: non so cosa manca.")
        return "\n".join(lines)
    if not pantry:
        return ((future_note + "\n" if future_note else "") +
                "Nessuna dieta in corso, ma la dispensa è vuota o non compilata: chiedi all'utente cosa ha in casa "
                "(frigo, dispensa) e salvalo con pantry_update, poi proponi le ricette.")
    today = _today()
    soon, rest = [], []
    for p in pantry:
        label = p["name"] + (f" ({p['label']})" if p["label"] else "")
        if p["expires"] and (date.fromisoformat(p["expires"]) - today).days <= 3:
            soon.append(f"{label} — scade il {p['expires']}" + (" (data stimata)" if p.get("estimated") else ""))
        else:
            rest.append(label)
    prof = t.profile or {}
    lines = [future_note or "Nessuna dieta in corso: puoi proporre ricette libere."]
    if soon:
        lines.append("DA USARE PER PRIMI (in scadenza): " + "; ".join(soon))
    lines.append("In dispensa: " + "; ".join(rest))
    lines.append("Sempre disponibili di base: acqua, sale, pepe, olio, aceto (se l'utente non dice il contrario).")
    if prof.get("allergies") or prof.get("diet") or prof.get("dislikes"):
        lines.append(f"Vincoli: regime {prof.get('diet') or 'n.d.'}; allergie {', '.join(prof.get('allergies') or []) or 'nessuna'};"
                     f" non gradisce {', '.join(prof.get('dislikes') or []) or 'niente'}.")
    return "\n".join(lines)


# ===========================================================================
# Ricettario: la ricetta come card in chat (con ⭐ Salva) e le ricette salvate dalla famiglia
# ===========================================================================
class RecipeIngredientIn(BaseModel):
    name: str = Field(description="Ingrediente, es. 'zucchine'")
    quantity: str = Field(default="", description="Quantità per le porzioni indicate, es. '300 g', '2', 'q.b.'")


class RecipeCardInput(BaseModel):
    title: str = Field(description="Nome del piatto, es. 'Frittata di zucchine e menta'")
    servings: int = Field(default=2, description="Porzioni")
    minutes: int | None = Field(default=None, description="Tempo totale in minuti")
    kcal: int | None = Field(default=None, description="kcal stimate PER PORZIONE")
    ingredients: list[RecipeIngredientIn] = Field(description="Ingredienti con le quantità")
    steps: list[str] = Field(description="Passaggi, uno per voce, brevi e in ordine")
    tips: list[str] = Field(default_factory=list, description="0-3 consigli (varianti, conservazione)")
    tags: list[str] = Field(default_factory=list, description="1-4 etichette: veloce, vegetariana, forno, svuotafrigo…")


@tool(args_schema=RecipeCardInput)
async def recipe_card(title: str, ingredients: list, steps: list, servings: int = 2, minutes: int | None = None,
                      kcal: int | None = None, tips: list | None = None, tags: list | None = None) -> str:
    """Mostra una ricetta COMPLETA come card nell'app (con il pulsante ⭐ Salva nel ricettario). Usalo ogni volta
    che dai una ricetta intera: nel messaggio poi scrivi solo 1-2 righe (perché questa, cosa usa della dispensa),
    NON ripetere ingredienti e passaggi. Per semplici idee di piatti senza procedimento non serve."""
    if _cookbook is None:
        return "Ricettario non disponibile: scrivi la ricetta nel messaggio."
    t = _turn()
    data = {"title": title, "servings": servings, "minutes": minutes, "kcal": kcal,
            "ingredients": [i.model_dump() if hasattr(i, "model_dump") else dict(i) for i in ingredients],
            "steps": list(steps), "tips": list(tips or []), "tags": list(tags or [])}
    try:
        rid = await _cookbook.add(_hh(), data)
    except ValueError as e:
        return f"Ricetta non valida ({e}): scrivila nel messaggio."
    t.recipe_cards.append(await _cookbook.get(_hh(), rid))
    return (f"Card della ricetta «{title}» mostrata (con ⭐ Salva). Resta tra le ricette recenti per 7 giorni. "
            "Nel messaggio NON ripetere ingredienti e passaggi.")


class SavedRecipesInput(BaseModel):
    query: str | None = Field(default=None, description="Parole da cercare (piatto o ingrediente); vuoto = tutte")


@tool(args_schema=SavedRecipesInput)
async def saved_recipes(query: str | None = None) -> str:
    """Ricette del ricettario di famiglia (salvate con ⭐ e proposte negli ultimi 7 giorni), con cosa manca in
    dispensa. Usalo per "rifammi quella frittata", "cosa avevamo salvato?" e, prima di inventare, per proporre
    una ricetta salvata che si può fare con quello che c'è."""
    from .cookbook import missing_ingredients
    if _cookbook is None:
        return "Ricettario non disponibile."
    rows = await _cookbook.search(_hh(), query)
    if not rows:
        return "Nessuna ricetta trovata nel ricettario" + (f" per «{query}»." if query else ".")
    pantry = await _household.pantry(_hh()) if _household is not None else []
    out = []
    for r in rows:
        miss = missing_ingredients(r, pantry) if pantry else None
        out.append(f"- [{r['id']}] {r['title']} ({'salvata' if r['saved'] else 'recente'}"
                   + (f", {r['minutes']} min" if r["minutes"] else "") + ")"
                   + (f" · manca: {', '.join(i['name'] for i in miss)}" if miss else " · si può fare con la dispensa"
                      if miss == [] else ""))
    return "\n".join(out) + "\nPer mostrarne una usa recipe_show con l'id."


@tool
async def recipe_show(recipe_id: int) -> str:
    """Mostra di nuovo come card una ricetta del ricettario (id da saved_recipes)."""
    if _cookbook is None:
        return "Ricettario non disponibile."
    r = await _cookbook.get(_hh(), int(recipe_id))
    if r is None:
        return "Ricetta non trovata."
    _turn().recipe_cards.append(r)
    return f"Card di «{r['title']}» mostrata: nel messaggio non ripetere la ricetta."


CHEF_TOOLS = [pantry_for_recipes, recipe_card, saved_recipes, recipe_show]  # + pantry_update, shopping_add (build_tools)


SHOPPING_TOOLS = [shopping_list, shopping_add, shopping_remove, shopping_from_plan, pantry_view, pantry_update]


# ===========================================================================
# Casa: manutenzioni, scadenze, bollette
# ===========================================================================
@tool
async def home_tasks() -> str:
    """Elenca scadenze e manutenzioni di casa (con id, data, ricorrenza)."""
    if _household is None:
        return "Scadenze di casa non disponibili."
    tasks = await _household.tasks(_hh())
    if not tasks:
        return "Nessuna scadenza o manutenzione registrata."
    today = _today()
    lines = []
    for t in tasks:
        when = "senza data"
        if t["due_date"]:
            d = date.fromisoformat(t["due_date"])
            left = (d - today).days
            when = f"{d:%d/%m/%Y}" + (" (SCADUTA)" if left < 0 else " (oggi)" if left == 0 else f" (tra {left} gg)")
        extra = " · ".join(x for x in (RECURRENCE_IT.get(t["recurrence"]),
                                       f"{t['amount']:.2f} €" if t["amount"] else None, t["notes"]) if x)
        lines.append(f"- id={t['id']} · [{t['kind']}] {t['title']} · {when}" + (f" · {extra}" if extra else ""))
    return "\n".join(lines)


class TaskInput(BaseModel):
    title: str = Field(description="Cosa fare/pagare, es. 'Revisione caldaia', 'Bolletta luce', 'Cambio filtri condizionatore'")
    kind: Literal["manutenzione", "scadenza", "bolletta", "pulizia", "acquisto", "altro"]
    due_date: str | None = Field(default=None, description="Scadenza yyyy-MM-dd")
    recurrence: Literal["none", "weekly", "monthly", "quarterly", "semiannual", "yearly"] = Field(
        default="none", description="Ripetizione: una volta, ogni settimana/mese/3 mesi/6 mesi/anno")
    amount: float | None = Field(default=None, description="Importo previsto in euro (bollette, rate)")
    notes: str | None = None
    remind_days_before: int = Field(default=3, description="Giorni di preavviso nel briefing")


@tool(args_schema=TaskInput)
async def home_task_add(title: str, kind: str, due_date: str | None = None, recurrence: str = "none",
                        amount: float | None = None, notes: str | None = None, remind_days_before: int = 3) -> str:
    """Registra una scadenza, una manutenzione o una bolletta di casa (con eventuale ricorrenza)."""
    if _household is None:
        return "Scadenze di casa non disponibili."
    try:
        tid = await _household.task_add(_hh(), title, kind, due_date, recurrence, amount, notes, remind_days_before)
    except ValueError:
        return "Data non valida: usa yyyy-MM-dd."
    return (f"Registrato (id={tid}): {title}" + (f", scadenza {due_date}" if due_date else "") +
            f", {RECURRENCE_IT.get(recurrence, '')}. Lo ricorderò nel briefing {remind_days_before} giorni prima.")


@tool
async def home_task_done(task_id: int) -> str:
    """Segna come fatta una scadenza/manutenzione: se è ricorrente passa alla prossima data."""
    if _household is None:
        return "Scadenze di casa non disponibili."
    res = await _household.task_done(_hh(), task_id, _today())
    if res is None:
        return "Scadenza non trovata: rileggi l'elenco per l'id giusto."
    return f"Fatto: {res['title']}." + (f" Prossima scadenza: {res['next_due']}." if res["next_due"] else "")


@tool
async def home_task_remove(task_id: int) -> str:
    """Elimina una scadenza/manutenzione registrata per errore o non più valida."""
    if _household is None:
        return "Scadenze di casa non disponibili."
    return "Eliminata." if await _household.task_remove(_hh(), task_id) else "Scadenza non trovata."


HOME_TOOLS = [home_tasks, home_task_add, home_task_done, home_task_remove]
