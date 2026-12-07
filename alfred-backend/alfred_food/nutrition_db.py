"""Valori nutrizionali per 100 g: tabella locale (es. CREA) → USDA FoodData Central, con cache SQLite."""
from __future__ import annotations

import asyncio
import csv
import difflib
import json
import logging
import re
import sqlite3
import time
import unicodedata
from typing import Any

import httpx

from .config import FoodConfig
from .schemas import Per100g

log = logging.getLogger(__name__)

USDA_SEARCH = "https://api.nal.usda.gov/fdc/v1/foods/search"
# Dati "generici" (non prodotti confezionati di marca): più adatti a piatti fotografati
USDA_DATA_TYPES = ["Foundation", "SR Legacy", "Survey (FNDDS)"]

# id nutrienti FDC
N_ENERGY_KCAL = (1008, 2047, 2048)  # Energy; Atwater general; Atwater specific (Foundation)
N_PROTEIN = 1003
N_FAT = 1004
N_CARBS = 1005


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()


def parse_usda_food(food: dict[str, Any]) -> Per100g | None:
    """Estrae kcal e macro per 100 g da un risultato di /foods/search."""
    kcal = protein = fat = carbs = None
    for n in food.get("foodNutrients", []):
        nid = n.get("nutrientId")
        val = n.get("value")
        if val is None:
            continue
        unit = str(n.get("unitName", "")).upper()
        if nid in N_ENERGY_KCAL and unit == "KCAL" and kcal is None:
            kcal = float(val)
        elif nid == N_PROTEIN:
            protein = float(val)
        elif nid == N_FAT:
            fat = float(val)
        elif nid == N_CARBS:
            carbs = float(val)
    if kcal is None:
        return None
    return Per100g(kcal, protein, carbs, fat, source=f"usda:{food.get('fdcId')} {food.get('description', '')}".strip())


class LocalTable:
    """CSV con colonne: nome,kcal,proteine,carboidrati,grassi (valori per 100 g, separatore , o ;)."""

    def __init__(self, path: str, min_ratio: float = 0.82):
        self.rows: dict[str, Per100g] = {}
        self.min_ratio = min_ratio
        with open(path, newline="", encoding="utf-8") as f:
            sample = f.read(2048)
            f.seek(0)
            dialect = csv.Sniffer().sniff(sample, delimiters=",;")
            for r in csv.DictReader(f, dialect=dialect):
                try:
                    name = r["nome"].strip()
                    self.rows[_norm(name)] = Per100g(
                        kcal=float(r["kcal"].replace(",", ".")),
                        protein=_f(r.get("proteine")), carbs=_f(r.get("carboidrati")), fat=_f(r.get("grassi")),
                        source=f"local:{name}",
                    )
                except (KeyError, ValueError):
                    continue
        log.info("Tabella locale: %d alimenti da %s", len(self.rows), path)

    def lookup(self, name_it: str) -> Per100g | None:
        key = _norm(name_it)
        if key in self.rows:
            return self.rows[key]
        match = difflib.get_close_matches(key, self.rows.keys(), n=1, cutoff=self.min_ratio)
        return self.rows[match[0]] if match else None


def _f(v: str | None) -> float | None:
    try:
        return float(v.replace(",", ".")) if v not in (None, "") else None
    except ValueError:
        return None


class NutritionDB:
    def __init__(self, cfg: FoodConfig, http: httpx.AsyncClient | None = None):
        self.cfg = cfg
        self.http = http or httpx.AsyncClient(timeout=cfg.usda_timeout_s)
        self.local = LocalTable(cfg.local_table_csv) if cfg.local_table_csv else None
        self._db = sqlite3.connect(cfg.cache_db, check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS usda (q TEXT PRIMARY KEY, json TEXT, ts REAL)")
        self._db.commit()
        self._lock = asyncio.Lock()

    async def lookup(self, name_it: str, db_query: str) -> Per100g | None:
        if self.local:
            hit = self.local.lookup(name_it)
            if hit:
                return hit
        return await self._usda(db_query)

    async def _usda(self, query: str) -> Per100g | None:
        q = _norm(query)
        if not q:
            return None
        cached = await self._cache_get(q)
        if cached is not None:
            return Per100g(**cached) if cached else None  # {} = "non trovato" in cache
        if not self.cfg.usda_api_key:
            log.warning("USDA_API_KEY mancante: uso solo le stime del modello")
            return None
        try:
            r = await self.http.post(
                USDA_SEARCH,
                params={"api_key": self.cfg.usda_api_key},
                json={"query": query, "dataType": USDA_DATA_TYPES, "pageSize": 5},
            )
            r.raise_for_status()
            foods = r.json().get("foods", [])
        except (httpx.HTTPError, ValueError) as e:
            log.warning("USDA errore per %r: %s", query, e)
            return None  # niente cache: riproverà la prossima volta

        best = self._pick(query, foods)
        await self._cache_put(q, best.__dict__ if best else {})
        return best

    @staticmethod
    def _pick(query: str, foods: list[dict]) -> Per100g | None:
        """Sceglie il risultato più simile alla query tra quelli con kcal valide."""
        qn = _norm(query)
        scored = []
        for i, food in enumerate(foods):
            p = parse_usda_food(food)
            if not p:
                continue
            sim = difflib.SequenceMatcher(None, qn, _norm(food.get("description", ""))).ratio()
            scored.append((sim - i * 0.02, p))  # leggero premio al ranking USDA
        return max(scored, key=lambda t: t[0])[1] if scored else None

    async def _cache_get(self, q: str) -> dict | None:
        async with self._lock:
            row = self._db.execute("SELECT json, ts FROM usda WHERE q = ?", (q,)).fetchone()
        if not row:
            return None
        if time.time() - row[1] > self.cfg.cache_ttl_days * 86400:
            return None
        return json.loads(row[0])

    async def _cache_put(self, q: str, value: dict) -> None:
        async with self._lock:
            self._db.execute("INSERT OR REPLACE INTO usda VALUES (?, ?, ?)", (q, json.dumps(value), time.time()))
            self._db.commit()

    async def aclose(self) -> None:
        await self.http.aclose()
        self._db.close()
