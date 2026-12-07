"""Ricette reali da Spoonacular per la Nutrizionista, con quota giornaliera protetta.

- Una sola chiamata per ricerca: /recipes/complexSearch con nutrizione e informazioni incluse.
- Allergie e regime del profilo diventano filtri (`intolerances`, `diet`): le ricette escluse non arrivano nemmeno.
- Cache su SQLite (7 giorni): la stessa ricerca non consuma punti due volte.
- Budget: i punti usati si leggono dagli header di risposta (X-API-Quota-*) e si salvano, così un riavvio non
  azzera il conteggio. Sotto la riserva il tool risponde "quota esaurita" senza chiamare l'API.
  La quota si azzera a mezzanotte UTC; un 402 blocca le chiamate fino ad allora.
- Il piano gratuito richiede di citare la fonte: ogni ricetta porta il link all'originale.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import aiosqlite
import httpx

log = logging.getLogger(__name__)

BASE_URL = "https://api.spoonacular.com"

# Allergie/intolleranze in italiano → intolleranze supportate da Spoonacular
INTOLERANCES = {
    "lattosio": "dairy", "latte": "dairy", "latticini": "dairy", "formaggi": "dairy",
    "uova": "egg", "uovo": "egg",
    "glutine": "gluten", "celiachia": "gluten", "celiaco": "gluten",
    "cereali": "grain",
    "arachidi": "peanut", "noccioline": "peanut",
    "pesce": "seafood",
    "crostacei": "shellfish", "frutti di mare": "shellfish", "molluschi": "shellfish",
    "sesamo": "sesame",
    "soia": "soy",
    "solfiti": "sulfite",
    "frutta a guscio": "tree nut", "noci": "tree nut", "nocciole": "tree nut", "mandorle": "tree nut",
    "anacardi": "tree nut", "pistacchi": "tree nut",
    "grano": "wheat", "frumento": "wheat",
}
DIETS = {
    "vegetariano": "vegetarian", "vegetariana": "vegetarian", "vegano": "vegan", "vegana": "vegan",
    "pescetariano": "pescetarian", "pescetariana": "pescetarian", "senza glutine": "gluten free",
    "chetogenica": "ketogenic", "keto": "ketogenic", "paleo": "paleo",
}


def profile_filters(profile: dict[str, Any]) -> tuple[list[str], str | None]:
    """Dal profilo: intolleranze Spoonacular (senza duplicati) e dieta."""
    found: list[str] = []
    for raw in profile.get("allergies") or []:
        low = str(raw).lower()
        for it, en in INTOLERANCES.items():
            if it in low and en not in found:
                found.append(en)
    diet = None
    low_diet = str(profile.get("diet") or "").lower()
    for it, en in DIETS.items():
        if it in low_diet:
            diet = en
            break
    return found, diet


class QuotaExhausted(Exception):
    pass


@dataclass
class SpoonacularConfig:
    api_key: str | None = field(default_factory=lambda: os.getenv("SPOONACULAR_API_KEY") or None)
    # Punti al giorno del tuo piano (dashboard di spoonacular.com). Prudente: 50.
    daily_points: float = field(default_factory=lambda: float(os.getenv("SPOONACULAR_DAILY_POINTS", "50")))
    # Punti da non toccare mai (margine per errori di stima)
    reserve: float = field(default_factory=lambda: float(os.getenv("SPOONACULAR_RESERVE", "5")))
    cache_db: str = field(default_factory=lambda: os.getenv("RECIPES_CACHE_DB", "recipes_cache.sqlite3"))
    cache_ttl_s: int = 7 * 24 * 3600
    timeout_s: float = 12.0
    max_results: int = 3


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class SpoonacularClient:
    def __init__(self, cfg: SpoonacularConfig | None = None, http: httpx.AsyncClient | None = None):
        self.cfg = cfg or SpoonacularConfig()
        self.http = http or httpx.AsyncClient(base_url=BASE_URL, timeout=self.cfg.timeout_s)
        self.db: aiosqlite.Connection | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.api_key)

    async def open(self) -> "SpoonacularClient":
        self.db = await aiosqlite.connect(self.cfg.cache_db)
        await self.db.executescript(
            "CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, ts INTEGER, data TEXT);"
            "CREATE TABLE IF NOT EXISTS quota (day TEXT PRIMARY KEY, used REAL, blocked INTEGER DEFAULT 0);")
        await self.db.commit()
        return self

    async def aclose(self) -> None:
        await self.http.aclose()
        if self.db:
            await self.db.close()

    # ---------------- quota ----------------
    async def _quota(self) -> tuple[float, bool]:
        cur = await self.db.execute("SELECT used, blocked FROM quota WHERE day=?", (_today_utc(),))
        row = await cur.fetchone()
        return (float(row[0]), bool(row[1])) if row else (0.0, False)

    async def _set_quota(self, used: float | None = None, blocked: bool | None = None) -> None:
        cur_used, cur_blocked = await self._quota()
        await self.db.execute(
            "INSERT INTO quota(day, used, blocked) VALUES(?,?,?) ON CONFLICT(day) DO UPDATE SET used=excluded.used, "
            "blocked=excluded.blocked",
            (_today_utc(), cur_used if used is None else used, int(cur_blocked if blocked is None else blocked)))
        await self.db.commit()

    async def points_left(self) -> float:
        used, blocked = await self._quota()
        return 0.0 if blocked else max(0.0, self.cfg.daily_points - used)

    # ---------------- ricerca ----------------
    async def search(self, **params: Any) -> list[dict]:
        """complexSearch con nutrizione. Solleva QuotaExhausted se il budget non basta."""
        params = {k: v for k, v in params.items() if v not in (None, "", [])}
        number = min(int(params.pop("number", self.cfg.max_results)), 5)
        query = {**params, "number": number, "addRecipeInformation": "true", "addRecipeNutrition": "true",
                 "instructionsRequired": "true", "fillIngredients": "false"}
        key = hashlib.sha256(json.dumps(query, sort_keys=True).encode()).hexdigest()
        cur = await self.db.execute("SELECT ts, data FROM cache WHERE k=?", (key,))
        row = await cur.fetchone()
        if row and time.time() - row[0] < self.cfg.cache_ttl_s:
            return json.loads(row[1])

        estimated = 1 + number * 0.01 + number * 0.1 + 0.1  # richiesta + risultati + nutrizione (stima prudente)
        if await self.points_left() - estimated < self.cfg.reserve:
            raise QuotaExhausted()
        resp = await self.http.get("/recipes/complexSearch", params=query, headers={"x-api-key": self.cfg.api_key})
        if resp.status_code == 402:
            await self._set_quota(blocked=True)
            raise QuotaExhausted()
        resp.raise_for_status()
        await self._record_usage(resp, estimated)
        recipes = [compact_recipe(r) for r in (resp.json().get("results") or [])]
        await self.db.execute("INSERT OR REPLACE INTO cache(k, ts, data) VALUES(?,?,?)",
                              (key, int(time.time()), json.dumps(recipes, ensure_ascii=False)))
        await self.db.commit()
        return recipes

    async def _record_usage(self, resp: httpx.Response, estimated: float) -> None:
        used_hdr = resp.headers.get("X-API-Quota-Used")
        req_hdr = resp.headers.get("X-API-Quota-Request")
        used, _ = await self._quota()
        try:
            if used_hdr is not None:      # totale del giorno secondo Spoonacular: il dato più affidabile
                used = float(used_hdr)
            else:
                used += float(req_hdr) if req_hdr is not None else estimated
        except ValueError:
            used += estimated
        await self._set_quota(used=used)
        log.info("Spoonacular: %.1f/%.0f punti usati oggi", used, self.cfg.daily_points)


def _nutrient(rec: dict, name: str) -> float | None:
    for n in (rec.get("nutrition") or {}).get("nutrients") or []:
        if str(n.get("name", "")).lower() == name.lower():
            try:
                return float(n.get("amount"))
            except (TypeError, ValueError):
                return None
    return None


def compact_recipe(rec: dict) -> dict:
    """Solo ciò che serve all'agent (meno token): valori per porzione, ingredienti in grammi se disponibili."""
    ingredients = []
    for ing in (rec.get("nutrition") or {}).get("ingredients") or []:
        amount, unit = ing.get("amount"), ing.get("unit") or ""
        ingredients.append(f"{ing.get('name')} {amount:g} {unit}".strip() if isinstance(amount, (int, float))
                           else str(ing.get("name")))
    servings = rec.get("servings") or 1
    out = {
        "title": rec.get("title"),
        "kcal": round(_nutrient(rec, "Calories") or 0) or None,
        "protein_g": round(_nutrient(rec, "Protein") or 0) or None,
        "carbs_g": round(_nutrient(rec, "Carbohydrates") or 0) or None,
        "fat_g": round(_nutrient(rec, "Fat") or 0) or None,
        "servings": servings,
        "minutes": rec.get("readyInMinutes"),
        # le quantità degli ingredienti di nutrition.ingredients sono per porzione
        "ingredients": ingredients[:15],
        "url": rec.get("sourceUrl") or rec.get("spoonacularSourceUrl"),
        "source": rec.get("sourceName") or "Spoonacular",
    }
    return {k: v for k, v in out.items() if v not in (None, [], "")}


def format_recipes(recipes: list[dict]) -> str:
    if not recipes:
        return "Nessuna ricetta trovata con questi filtri: allarga la ricerca (meno vincoli o altra query)."
    lines = ["Ricette trovate (valori PER PORZIONE; cita la fonte con il link):"]
    for i, r in enumerate(recipes, 1):
        macro = ", ".join(f"{lbl} {r[k]} g" for lbl, k in (("P", "protein_g"), ("C", "carbs_g"), ("G", "fat_g")) if k in r)
        head = f"{i}. {r['title']} — {r.get('kcal', '?')} kcal" + (f" ({macro})" if macro else "")
        if r.get("minutes"):
            head += f", {r['minutes']} min"
        lines.append(head)
        if r.get("ingredients"):
            lines.append("   Ingredienti per porzione: " + "; ".join(r["ingredients"]))
        if r.get("url"):
            lines.append(f"   Fonte: {r['source']} · {r['url']}")
    return "\n".join(lines)
