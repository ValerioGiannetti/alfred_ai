"""Casa e vita quotidiana: lista della spesa, dispensa e scadenze di casa, CONDIVISE dalla famiglia.

I dati stanno in SQLite (stesso file dello Store) per `household` = familyId: tutti i membri della famiglia
vedono e modificano la stessa lista della spesa e le stesse scadenze.
Niente LLM qui: solo dati e regole (somma delle quantità, ricorrenze, reparti, lista dal piano alimentare).
"""
from __future__ import annotations

import calendar
import re
import time
from datetime import date, timedelta
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS shopping (
  id INTEGER PRIMARY KEY AUTOINCREMENT, household TEXT NOT NULL, name TEXT NOT NULL, qty REAL, unit TEXT,
  category TEXT NOT NULL, checked INTEGER NOT NULL DEFAULT 0, source TEXT, added_by TEXT, updated INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS shopping_h ON shopping(household);
CREATE TABLE IF NOT EXISTS pantry (
  id INTEGER PRIMARY KEY AUTOINCREMENT, household TEXT NOT NULL, name TEXT NOT NULL, qty REAL, unit TEXT,
  expires TEXT, updated INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS pantry_h ON pantry(household);
CREATE TABLE IF NOT EXISTS home_tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, household TEXT NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL,
  due_date TEXT, recurrence TEXT NOT NULL DEFAULT 'none', amount REAL, notes TEXT,
  remind_days_before INTEGER NOT NULL DEFAULT 3, last_done TEXT, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS home_tasks_h ON home_tasks(household);
"""

TASK_KINDS = ("manutenzione", "scadenza", "bolletta", "pulizia", "acquisto", "altro")
RECURRENCES = {"none": 0, "weekly": -7, "monthly": 1, "quarterly": 3, "semiannual": 6, "yearly": 12}
RECURRENCE_IT = {"none": "una volta", "weekly": "ogni settimana", "monthly": "ogni mese", "quarterly": "ogni 3 mesi",
                 "semiannual": "ogni 6 mesi", "yearly": "ogni anno"}

# Reparti del supermercato (ordine di giro tipico) e parole chiave
CATEGORIES = [
    ("Frutta e verdura", "mela mele pera banana arancia limone kiwi frutti bosco mirtilli fragole uva pesca albicocca "
                         "insalata lattuga rucola spinaci zucchine pomodori pomodorini carote patate cipolla aglio "
                         "broccoli cavolo melanzane peperoni funghi zucca verdure frutta avocado finocchi sedano"),
    ("Pane e cereali", "pane pasta riso avena fiocchi farro orzo quinoa cous gallette fette biscottate cracker "
                       "farina muesli cereali piadina tortillas grano saraceno"),
    ("Carne e pesce", "pollo tacchino manzo maiale vitello carne bresaola prosciutto salmone tonno merluzzo orata "
                      "branzino pesce gamberi uova uovo albume"),
    ("Latticini e alternative", "latte yogurt skyr formaggio parmigiano grana mozzarella ricotta fiocchi burro "
                                "bevanda soia bevanda mandorla tofu tempeh kefir"),
    ("Dispensa", "olio aceto sale pepe spezie legumi ceci lenticchie fagioli piselli passata pelati miele "
                 "marmellata cioccolato caffè tè noci mandorle nocciole semi frutta secca burro arachidi"),
    ("Surgelati", "surgelato surgelati gelato"),
    ("Casa e igiene", "detersivo sapone shampoo carta igienica scottex spugne sacchetti dentifricio"),
]
OTHER = "Altro"

_QTY = re.compile(r"^(?P<name>.*?)\s+(?P<qty>\d+(?:[.,]\d+)?)\s*(?P<unit>kg|g|gr|ml|cl|l)\b\.?\s*(?P<rest>.*)$", re.I)


def category_of(name: str) -> str:
    low = name.lower()
    for cat, words in CATEGORIES:
        if any(re.search(rf"\b{re.escape(w)}", low) for w in words.split()):
            return cat
    return OTHER


def norm_unit(qty: float | None, unit: str | None) -> tuple[float | None, str | None]:
    u = (unit or "").lower().strip() or None
    if qty is None or u is None:
        return qty, u
    if u in ("kg",):
        return qty * 1000, "g"
    if u in ("gr",):
        return qty, "g"
    if u == "l":
        return qty * 1000, "ml"
    if u == "cl":
        return qty * 10, "ml"
    return qty, u


def fmt_qty(qty: float | None, unit: str | None) -> str:
    if qty is None:
        return ""
    if unit == "g" and qty >= 1000:
        return f"{qty / 1000:g} kg"
    if unit == "ml" and qty >= 1000:
        return f"{qty / 1000:g} l"
    if unit == "pz":
        return f"{qty:g}"
    return f"{qty:g} {unit or ''}".strip()


def parse_ingredients(detail: str | None) -> list[dict]:
    """'Avena 60 g, yogurt greco 150 g, mirtilli' → [{name, qty, unit}] (quantità normalizzate in g/ml)."""
    out = []
    queue = [p for p in re.split(r",(?!\d)|;|\+|\n", detail or "")]
    while queue:
        part = queue.pop(0).strip(" .-–—()")
        if not part:
            continue
        m = _QTY.match(part)
        if m:
            qty, unit = norm_unit(float(m.group("qty").replace(",", ".")), m.group("unit"))
            name = m.group("name").strip(" :")
            rest = m.group("rest").strip()
            if rest.lower().startswith("e "):      # "latte 200 ml e banana"
                queue.insert(0, rest[2:])
        elif (c := re.match(r"^(\d+)\s+(.+)$", part)):  # "2 uova", "1 banana"
            qty, unit, name = float(c.group(1)), "pz", c.group(2)
        else:
            qty, unit = None, None
            name = re.sub(r"\s*\bq\.?\s*b\.?$", "", part, flags=re.I)  # "sale q.b."
        name = re.sub(r"\s+", " ", name).strip()
        if name and len(name) <= 60:
            out.append({"name": name[0].upper() + name[1:], "qty": qty, "unit": unit})
    return out


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def next_due(due: date, recurrence: str, today: date) -> date | None:
    """Prossima scadenza dopo averla completata (sempre nel futuro rispetto a oggi)."""
    step = RECURRENCES.get(recurrence, 0)
    if step == 0:
        return None
    def adv(d: date) -> date:
        return d + timedelta(days=7) if step < 0 else add_months(d, step)
    nxt = adv(due)              # fatta in anticipo: si passa comunque al giro successivo
    while nxt <= today:
        nxt = adv(nxt)
    return nxt


# Durata tipica in giorni (confezione chiusa, frigo per i freschi): serve a STIMARE la scadenza quando l'utente
# non la indica. Ordine importante: prima i casi specifici ("latte uht" prima di "latte", "fiocchi di latte").
SHELF_LIFE: list[tuple[str, int]] = [
    (r"\b(uht|lunga conservazione)\b", 90), (r"fiocchi di latte", 10), (r"bevanda (di )?(soia|mandorl|avena|riso)", 180),
    (r"\blatte\b", 6), (r"\b(yogurt|skyr|kefir)\b", 21), (r"\b(mozzarell|burrata|stracciatell)", 5), (r"\bricotta\b", 7),
    (r"\b(parmigian|grana|pecorino)", 60), (r"\bburro\b", 60), (r"\bformagg", 20), (r"\btofu\b|\btempeh\b", 14),
    (r"\buov[ao]\b", 28), (r"macinat|hamburger|salsicc", 1), (r"\b(pollo|tacchino)\b", 2),
    (r"\b(manzo|maiale|vitello|agnello|carne)\b", 3),
    (r"\b(salmone|merluzzo|orata|branzino|pesce|gamber|tonno fresco)\b", 1),
    (r"\b(prosciutto|bresaola|salame|mortadella|speck|affettat)", 5),
    (r"\b(passata|pelati|polpa|scatola|lattina|tonno|ceci|fagioli|piselli|lenticchie)\b", 365),
    (r"pane in cassetta|pancarr", 10), (r"\b(pane|focaccia|piadin)", 3),
    (r"\b(insalata|lattuga|rucola|spinaci|songino|valeriana)\b", 4), (r"\b(fragol|frutti di bosco|mirtill|lampon)", 3),
    (r"\bbanan", 5), (r"\b(mel[ae]|per[ae]|arance?|limon[ei]|mandarin|kiwi)\b", 21),
    (r"\b(pomodor|zucchin|peperon|melanzan|cetriol|broccol|cavol|finocch|funghi)", 6),
    (r"\b(carot|sedano|zucca)", 21), (r"\b(patat|cipoll|aglio)", 30),
    (r"\b(surgelat|gelato|frozen)", 120),
    (r"\b(pasta|riso|farro|orzo|quinoa|cous|farina|lenticchie secche|legumi secchi|spaghetti|fusilli|penne|rigatoni|"
     r"maccheroni|farfalle|linguine|tagliatelle secche|orecchiette|paccheri|mezze maniche)\b", 365),
    (r"\b(avena|fiocchi|cereali|muesli|granola)\b", 180),
    (r"\b(biscott|fette biscottate|cracker|gallett|grissin)", 120),
    (r"\b(olio|aceto|sale|zucchero|miele|caff[eè]|t[eè]|spezie|pepe)\b", 365),
    (r"\b(marmellat|confettur|cioccolat|nocciol|mandorl|noci|frutta secca|arachid)", 180),
]
CATEGORY_LIFE = {"Frutta e verdura": 7, "Carne e pesce": 2, "Latticini e alternative": 10, "Pane e cereali": 30,
                 "Dispensa": 180, "Surgelati": 120}


def shelf_life_days(name: str, extra: str = "") -> int | None:
    low = f"{name} {extra}".lower()
    for pat, days in SHELF_LIFE:
        if re.search(pat, low):
            return days
    return CATEGORY_LIFE.get(category_of(name))


def estimate_expiry(name: str, today: date, extra: str = "") -> str | None:
    days = shelf_life_days(name, extra)
    return (today + timedelta(days=days)).isoformat() if days else None


def _now() -> int:
    return int(time.time() * 1000)


def _cap(name: str) -> str:
    name = " ".join(str(name or "").split())[:80]
    return name[:1].upper() + name[1:]


class Household:
    def __init__(self, db):
        self.db = db

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        cur = await self.db.execute("PRAGMA table_info(pantry)")
        cols = {r[1] for r in await cur.fetchall()}
        for col, ddl in (("estimated", "INTEGER NOT NULL DEFAULT 0"), ("barcode", "TEXT"), ("added", "TEXT")):
            if col not in cols:   # colonne aggiunte dopo la prima versione
                await self.db.execute(f"ALTER TABLE pantry ADD COLUMN {col} {ddl}")
        await self.db.commit()

    # ---------------------------------------------------------------- spesa
    async def shopping(self, hh: str) -> list[dict]:
        cur = await self.db.execute(
            "SELECT id, name, qty, unit, category, checked, source FROM shopping WHERE household=? "
            "ORDER BY checked, category, name COLLATE NOCASE", (hh,))
        order = {c: i for i, (c, _) in enumerate(CATEGORIES)}
        rows = [{"id": r[0], "name": r[1], "qty": r[2], "unit": r[3], "category": r[4], "checked": bool(r[5]),
                 "source": r[6], "label": fmt_qty(r[2], r[3])} for r in await cur.fetchall()]
        return sorted(rows, key=lambda x: (x["checked"], order.get(x["category"], 99), x["name"].lower()))

    async def shopping_add(self, hh: str, items: list[dict], source: str = "manuale", by: str | None = None) -> int:
        """Aggiunge; se lo stesso articolo (non spuntato, stessa unità) c'è già, somma le quantità."""
        added = 0
        for it in items:
            name = _cap(it.get("name"))
            if not name:
                continue
            qty, unit = norm_unit(it.get("qty"), it.get("unit"))
            cur = await self.db.execute(
                "SELECT id, qty FROM shopping WHERE household=? AND checked=0 AND lower(name)=lower(?) "
                "AND coalesce(unit,'')=coalesce(?,'')", (hh, name, unit))
            row = await cur.fetchone()
            if row:
                if qty is not None:
                    await self.db.execute("UPDATE shopping SET qty=?, updated=? WHERE id=?",
                                          ((row[1] or 0) + qty, _now(), row[0]))
            else:
                await self.db.execute(
                    "INSERT INTO shopping(household,name,qty,unit,category,checked,source,added_by,updated) "
                    "VALUES(?,?,?,?,?,0,?,?,?)", (hh, name, qty, unit, it.get("category") or category_of(name),
                                                 source, by, _now()))
                added += 1
        await self.db.commit()
        return added

    async def shopping_set_checked(self, hh: str, item_id: int, checked: bool) -> None:
        await self.db.execute("UPDATE shopping SET checked=?, updated=? WHERE household=? AND id=?",
                              (int(checked), _now(), hh, item_id))
        await self.db.commit()

    async def shopping_remove(self, hh: str, *, ids: list[int] | None = None, names: list[str] | None = None,
                              checked_only: bool = False) -> int:
        n = 0
        if checked_only:
            cur = await self.db.execute("DELETE FROM shopping WHERE household=? AND checked=1", (hh,))
            n += cur.rowcount
        for i in ids or []:
            cur = await self.db.execute("DELETE FROM shopping WHERE household=? AND id=?", (hh, i))
            n += cur.rowcount
        for name in names or []:
            cur = await self.db.execute("DELETE FROM shopping WHERE household=? AND lower(name) LIKE ?",
                                        (hh, f"%{name.strip().lower()}%"))
            n += cur.rowcount
        await self.db.commit()
        return n

    async def shopping_from_plan(self, hh: str, plan_app: dict | None, start: date, days: int,
                                 by: str | None = None, replace_plan: bool = False) -> dict[str, Any]:
        """Ingredienti dei pasti del programma per `days` giorni da `start`, meno quanto c'è in dispensa.
        replace_plan=True: prima toglie le voci ancora da prendere di un piano precedente (niente doppioni)."""
        if not plan_app:
            return {"added": 0, "items": [], "reason": "nessun programma alimentare attivo"}
        if replace_plan:
            await self.db.execute("DELETE FROM shopping WHERE household=? AND source='piano' AND checked=0", (hh,))
            await self.db.commit()
        from .plans import DAYS
        by_day = {d.get("day"): d for d in plan_app.get("days", [])}
        p_start = plan_app.get("startDate")
        totals: dict[tuple[str, str | None], dict] = {}
        for i in range(max(1, min(days, 14))):
            day = start + timedelta(days=i)
            if p_start and day.isoformat() < p_start:
                continue
            for item in (by_day.get(DAYS[day.weekday()]) or {}).get("items", []):
                for ing in parse_ingredients(item.get("detail")):
                    key = (ing["name"].lower(), ing["unit"])
                    cur = totals.setdefault(key, {"name": ing["name"], "qty": None, "unit": ing["unit"]})
                    if ing["qty"] is not None:
                        cur["qty"] = (cur["qty"] or 0) + ing["qty"]
        pantry = {(p["name"].lower(), p["unit"]): p for p in await self.pantry(hh)}
        needed = []
        for key, it in totals.items():
            have = pantry.get(key)
            if have and have.get("qty") is not None and it["qty"] is not None:
                rest = it["qty"] - have["qty"]
                if rest <= 0:
                    continue
                it = {**it, "qty": rest}
            elif have and it["qty"] is None:
                continue  # c'è in dispensa e non serve una quantità precisa
            needed.append(it)
        added = await self.shopping_add(hh, needed, source="piano", by=by)
        return {"added": added, "items": needed}

    # ---------------------------------------------------------------- dispensa
    async def pantry(self, hh: str) -> list[dict]:
        cur = await self.db.execute("SELECT id, name, qty, unit, expires, estimated, barcode, added FROM pantry "
                                    "WHERE household=? ORDER BY expires IS NULL, expires, name COLLATE NOCASE", (hh,))
        return [{"id": r[0], "name": r[1], "qty": r[2], "unit": r[3], "expires": r[4], "estimated": bool(r[5]),
                 "barcode": r[6], "added": r[7], "label": fmt_qty(r[2], r[3]), "category": category_of(r[1])}
                for r in await cur.fetchall()]

    async def pantry_expiring(self, hh: str, today: date, days: int = 2) -> list[dict]:
        limit = (today + timedelta(days=days)).isoformat()
        return [p for p in await self.pantry(hh) if p["expires"] and p["expires"] <= limit]

    async def pantry_edit(self, hh: str, item_id: int, *, expires: str | None = None, qty: float | None = None,
                          name: str | None = None) -> bool:
        sets, args = [], []
        if expires is not None:
            sets += ["expires=?", "estimated=0"]
            args.append(date.fromisoformat(expires).isoformat() if expires else None)
        if qty is not None:
            sets.append("qty=?")
            args.append(qty)
        if name:
            sets.append("name=?")
            args.append(_cap(name))
        if not sets:
            return False
        cur = await self.db.execute(f"UPDATE pantry SET {', '.join(sets)}, updated=? WHERE household=? AND id=?",
                                    (*args, _now(), hh, item_id))
        await self.db.commit()
        return cur.rowcount > 0

    async def pantry_delete(self, hh: str, item_id: int) -> bool:
        cur = await self.db.execute("DELETE FROM pantry WHERE household=? AND id=?", (hh, item_id))
        await self.db.commit()
        return cur.rowcount > 0

    async def shopping_done(self, hh: str, today: date) -> list[dict]:
        """"Ho fatto la spesa": gli articoli spuntati passano in dispensa (scadenza stimata) e lasciano la lista."""
        moved = [i for i in await self.shopping(hh) if i["checked"]]
        if not moved:
            return []
        await self.pantry_set(hh, [{"name": i["name"], "qty": i["qty"], "unit": i["unit"],
                                    "expires": estimate_expiry(i["name"], today), "estimated": True,
                                    "added": today.isoformat()} for i in moved], "add")
        await self.shopping_remove(hh, checked_only=True)
        return moved

    async def pantry_set(self, hh: str, items: list[dict], mode: str = "add") -> None:
        """mode: add (somma), set (sostituisce la quantità), remove (toglie l'articolo o la quantità)."""
        for it in items:
            name = _cap(it.get("name"))
            if not name:
                continue
            qty, unit = norm_unit(it.get("qty"), it.get("unit"))
            cur = await self.db.execute("SELECT id, qty FROM pantry WHERE household=? AND lower(name)=lower(?) "
                                        "AND coalesce(unit,'')=coalesce(?,'')", (hh, name, unit))
            row = await cur.fetchone()
            if mode == "remove":
                if row and qty is not None and row[1] is not None and row[1] > qty:
                    await self.db.execute("UPDATE pantry SET qty=?, updated=? WHERE id=?", (row[1] - qty, _now(), row[0]))
                elif row:
                    await self.db.execute("DELETE FROM pantry WHERE id=?", (row[0],))
                continue
            est = 1 if it.get("estimated") and it.get("expires") else 0
            if row:
                new_qty = qty if mode == "set" or row[1] is None or qty is None else row[1] + qty
                # una nuova confezione: vale la scadenza più vicina tra le due (prima si consuma quella)
                await self.db.execute(
                    "UPDATE pantry SET qty=?, expires=CASE WHEN ? IS NULL THEN expires WHEN expires IS NULL OR ? < expires "
                    "OR estimated=1 THEN ? ELSE expires END, estimated=CASE WHEN ? IS NULL THEN estimated ELSE ? END, "
                    "barcode=coalesce(?, barcode), updated=? WHERE id=?",
                    (new_qty, it.get("expires"), it.get("expires"), it.get("expires"), it.get("expires"), est,
                     it.get("barcode"), _now(), row[0]))
            else:
                await self.db.execute(
                    "INSERT INTO pantry(household,name,qty,unit,expires,estimated,barcode,added,updated) "
                    "VALUES(?,?,?,?,?,?,?,?,?)", (hh, name, qty, unit, it.get("expires"), est, it.get("barcode"),
                                                  it.get("added") or date.today().isoformat(), _now()))
        await self.db.commit()

    # ---------------------------------------------------------------- scadenze di casa
    async def tasks(self, hh: str) -> list[dict]:
        cur = await self.db.execute(
            "SELECT id, title, kind, due_date, recurrence, amount, notes, remind_days_before, last_done "
            "FROM home_tasks WHERE household=? ORDER BY due_date IS NULL, due_date", (hh,))
        keys = ("id", "title", "kind", "due_date", "recurrence", "amount", "notes", "remind_days_before", "last_done")
        return [dict(zip(keys, r)) for r in await cur.fetchall()]

    async def task_add(self, hh: str, title: str, kind: str, due_date: str | None, recurrence: str = "none",
                       amount: float | None = None, notes: str | None = None, remind_days_before: int = 3) -> int:
        kind = kind if kind in TASK_KINDS else "altro"
        recurrence = recurrence if recurrence in RECURRENCES else "none"
        if due_date:
            date.fromisoformat(due_date)  # valida
        cur = await self.db.execute(
            "INSERT INTO home_tasks(household,title,kind,due_date,recurrence,amount,notes,remind_days_before,created) "
            "VALUES(?,?,?,?,?,?,?,?,?)", (hh, title.strip()[:120], kind, due_date, recurrence, amount, notes,
                                          max(0, min(int(remind_days_before), 60)), _now()))
        await self.db.commit()
        return cur.lastrowid

    async def task_done(self, hh: str, task_id: int, today: date) -> dict | None:
        """Segna fatto: se ricorrente passa alla prossima scadenza, altrimenti viene tolto."""
        t = next((x for x in await self.tasks(hh) if x["id"] == task_id), None)
        if t is None:
            return None
        nxt = next_due(date.fromisoformat(t["due_date"]), t["recurrence"], today) if t["due_date"] else None
        if nxt:
            await self.db.execute("UPDATE home_tasks SET due_date=?, last_done=? WHERE id=?",
                                  (nxt.isoformat(), today.isoformat(), task_id))
        else:
            await self.db.execute("DELETE FROM home_tasks WHERE id=?", (task_id,))
        await self.db.commit()
        return {**t, "next_due": nxt.isoformat() if nxt else None}

    async def task_remove(self, hh: str, task_id: int) -> bool:
        cur = await self.db.execute("DELETE FROM home_tasks WHERE household=? AND id=?", (hh, task_id))
        await self.db.commit()
        return cur.rowcount > 0

    async def tasks_due(self, hh: str, today: date) -> list[dict]:
        """Scadenze da ricordare oggi: dentro la finestra di preavviso o già passate."""
        out = []
        for t in await self.tasks(hh):
            if not t["due_date"]:
                continue
            due = date.fromisoformat(t["due_date"])
            if due - timedelta(days=t["remind_days_before"]) <= today:
                out.append({**t, "days_left": (due - today).days})
        return out


def household_of(user_id: str) -> str:
    """familyId dall'id utente "famiglia_membro" (la casa è condivisa dalla famiglia)."""
    return user_id.split("_", 1)[0]
