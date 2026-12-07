"""Ricettario di famiglia.

- **Salvate**: quelle che qualcuno ha salvato con ⭐ (dalla chat o dalla ricetta di un pasto del programma).
  Restano finché non si eliminano e sono condivise con tutta la famiglia, come spesa e dispensa.
- **Recenti**: le ricette proposte dal cuoco in chat, tenute 7 giorni anche se non salvate, così una ricetta
  sparita dalla chat si ritrova senza che la chat si riempia. Dopo 7 giorni si cancellano da sole.

Ogni ricetta è strutturata (ingredienti, passaggi, tempo, kcal): il cuoco la mostra come card, non come muro di testo.
"""
from __future__ import annotations

import json
import re
import time

RECENT_DAYS = 7
MAX_SAVED = 500

SCHEMA = """
CREATE TABLE IF NOT EXISTS recipes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, household TEXT NOT NULL, title TEXT NOT NULL, servings INTEGER, minutes INTEGER,
  kcal INTEGER, ingredients TEXT NOT NULL, steps TEXT NOT NULL, tips TEXT NOT NULL DEFAULT '[]',
  tags TEXT NOT NULL DEFAULT '[]', source TEXT NOT NULL DEFAULT 'cuoco', saved INTEGER NOT NULL DEFAULT 0,
  saved_by TEXT, created INTEGER NOT NULL, updated INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS recipes_h ON recipes(household, saved);
"""
_COLS = "id, title, servings, minutes, kcal, ingredients, steps, tips, tags, source, saved, saved_by, created"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _clean_list(v, limit: int, size: int = 300) -> list:
    return [x for x in (v or [])][:limit] if isinstance(v, list) else []


class Cookbook:
    def __init__(self, db):
        self.db = db

    async def setup(self) -> None:
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    def _row(self, r) -> dict:
        d = dict(zip(_COLS.split(", "), r))
        for k in ("ingredients", "steps", "tips", "tags"):
            d[k] = json.loads(d[k] or "[]")
        d["saved"] = bool(d["saved"])
        d["savedBy"] = (d.pop("saved_by") or "").split("_", 1)[-1] or None
        return d

    async def _cleanup(self, hh: str) -> None:
        old = int((time.time() - RECENT_DAYS * 86400) * 1000)
        await self.db.execute("DELETE FROM recipes WHERE household=? AND saved=0 AND created<?", (hh, old))

    # ------------------------------------------------------------------ scrittura
    async def add(self, hh: str, r: dict, source: str = "cuoco", saved_by: str | None = None) -> int:
        """Nuova ricetta (recente, o già salvata se saved_by). Stesso titolo già presente → aggiorna quella."""
        title = str(r.get("title") or "").strip()[:120]
        if not title:
            raise ValueError("Ricetta senza titolo")
        ingredients = [{"name": str(i.get("name", ""))[:80], "quantity": str(i.get("quantity", ""))[:40]}
                       for i in _clean_list(r.get("ingredients"), 40) if isinstance(i, dict) and i.get("name")]
        steps = [str(s)[:600] for s in _clean_list(r.get("steps"), 30) if str(s).strip()]
        if not ingredients or not steps:
            raise ValueError("Servono ingredienti e passaggi")
        tips = [str(s)[:300] for s in _clean_list(r.get("tips"), 10)]
        tags = sorted({_norm(str(t))[:30] for t in _clean_list(r.get("tags"), 8) if str(t).strip()})
        now = int(time.time() * 1000)
        vals = (int(r["servings"]) if r.get("servings") else None, int(r["minutes"]) if r.get("minutes") else None,
                int(r["kcal"]) if r.get("kcal") else None, json.dumps(ingredients, ensure_ascii=False),
                json.dumps(steps, ensure_ascii=False), json.dumps(tips, ensure_ascii=False),
                json.dumps(tags, ensure_ascii=False))
        cur = await self.db.execute("SELECT id, saved FROM recipes WHERE household=? AND lower(title)=?",
                                    (hh, title.lower()))
        old = await cur.fetchone()
        if old:
            saved = 1 if (old[1] or saved_by) else 0
            await self.db.execute(
                "UPDATE recipes SET servings=?, minutes=?, kcal=?, ingredients=?, steps=?, tips=?, tags=?, saved=?, "
                "saved_by=COALESCE(saved_by, ?), updated=?, created=CASE WHEN saved=0 THEN ? ELSE created END "
                "WHERE id=?", (*vals, saved, saved_by, now, now, old[0]))
            await self.db.commit()
            return old[0]
        await self._cleanup(hh)
        cur = await self.db.execute(
            "INSERT INTO recipes(household, title, servings, minutes, kcal, ingredients, steps, tips, tags, source, "
            "saved, saved_by, created, updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (hh, title, *vals, source, int(bool(saved_by)), saved_by, now, now))
        await self.db.commit()
        return cur.lastrowid

    async def set_saved(self, hh: str, rid: int, saved: bool, by: str | None = None) -> bool:
        if saved:
            cur = await self.db.execute("SELECT count(*) FROM recipes WHERE household=? AND saved=1", (hh,))
            if (await cur.fetchone())[0] >= MAX_SAVED:
                raise ValueError(f"Il ricettario è pieno ({MAX_SAVED} ricette)")
        cur = await self.db.execute(
            "UPDATE recipes SET saved=?, saved_by=CASE WHEN ? THEN COALESCE(saved_by, ?) ELSE NULL END, updated=?, "
            "created=? WHERE household=? AND id=?",
            (int(saved), int(saved), by, int(time.time() * 1000), int(time.time() * 1000), hh, rid))
        await self.db.commit()
        return cur.rowcount > 0

    async def delete(self, hh: str, rid: int) -> bool:
        cur = await self.db.execute("DELETE FROM recipes WHERE household=? AND id=?", (hh, rid))
        await self.db.commit()
        return cur.rowcount > 0

    # ------------------------------------------------------------------ lettura
    async def get(self, hh: str, rid: int) -> dict | None:
        cur = await self.db.execute(f"SELECT {_COLS} FROM recipes WHERE household=? AND id=?", (hh, rid))
        r = await cur.fetchone()
        return self._row(r) if r else None

    async def app_data(self, hh: str) -> dict:
        await self._cleanup(hh)
        await self.db.commit()
        cur = await self.db.execute(f"SELECT {_COLS} FROM recipes WHERE household=? ORDER BY saved DESC, created DESC",
                                    (hh,))
        rows = [self._row(r) for r in await cur.fetchall()]
        return {"saved": [r for r in rows if r["saved"]], "recent": [r for r in rows if not r["saved"]],
                "recentDays": RECENT_DAYS}

    async def search(self, hh: str, query: str | None = None, saved_only: bool = False, limit: int = 8) -> list[dict]:
        """Per il cuoco: parole della ricerca nel titolo, negli ingredienti o nei tag."""
        data = await self.app_data(hh)
        rows = data["saved"] + ([] if saved_only else data["recent"])
        words = [w for w in re.findall(r"\w+", _norm(query or "")) if len(w) > 2]
        if words:
            def hay(r):
                return _norm(r["title"] + " " + " ".join(i["name"] for i in r["ingredients"]) + " " + " ".join(r["tags"]))
            rows = [r for r in rows if all(w[:-1] in hay(r) for w in words)]   # w[:-1]: "frittate" trova "frittata"
        return rows[:limit]


def missing_ingredients(recipe: dict, pantry: list[dict]) -> list[dict]:
    """Ingredienti della ricetta che non risultano in dispensa (confronto sui nomi, tollerante)."""
    have = [_norm(p["name"]) for p in pantry]
    out = []
    for i in recipe["ingredients"]:
        n = _norm(i["name"])
        if n in ("sale", "pepe", "acqua", "olio", "olio evo", "olio extravergine d'oliva", "sale e pepe"):
            continue   # da cucina: si dà per scontato
        if not any(n in h or h in n or n.split()[0] == h.split()[0] for h in have if h):
            out.append(i)
    return out
