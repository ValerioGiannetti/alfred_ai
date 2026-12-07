"""Prodotti dal codice a barre: Open Food Facts (database aperto, gratuito, senza chiave; dati con licenza ODbL).

- Risultati in cache 30 giorni (anche i "non trovato", 1 giorno).
- Se un prodotto non c'è, il nome che la famiglia gli dà la prima volta viene ricordato per quel codice.
- Il codice a barre classico (EAN) NON contiene la scadenza: la stima arriva da household.estimate_expiry, oppure
  l'app la legge da un codice 2D GS1 o dalla foto della data.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import date

import httpx

from .household import category_of, estimate_expiry, norm_unit, shelf_life_days

log = logging.getLogger(__name__)

OFF_URL = "https://world.openfoodfacts.org/api/v2/product/{code}.json"
FIELDS = "product_name,product_name_it,generic_name_it,brands,quantity,product_quantity,product_quantity_unit," \
         "categories_tags,categories"
UA = os.getenv("OFF_USER_AGENT", "Alfred-Butler/1.0 (assistente personale; uso privato)")
QTY = re.compile(r"(?:(\d+)\s*[x×]\s*)?(\d+(?:[.,]\d+)?)\s*(kg|g|gr|ml|cl|l|lt)\b", re.I)


def parse_quantity(text: str | None) -> tuple[float | None, str | None]:
    """'500 g' → (500,'g'); '1 l' → (1000,'ml'); '6 x 125 g' → (750,'g')."""
    m = QTY.search(text or "")
    if not m:
        n = re.search(r"(\d+)\s*(pz|pezzi|uova)\b", text or "", re.I)
        return (float(n.group(1)), "pz") if n else (None, None)
    mult = int(m.group(1) or 1)
    unit = m.group(3).lower().replace("gr", "g").replace("lt", "l")
    return norm_unit(float(m.group(2).replace(",", ".")) * mult, unit)


# Categorie Open Food Facts (inglese) → parole italiane che capiscono reparti e stime delle scadenze
OFF_IT = {"pastas": "pasta", "milks": "latte", "uht milks": "latte uht", "yogurts": "yogurt", "cheeses": "formaggio",
          "breads": "pane", "biscuits": "biscotti", "frozen": "surgelati", "canned": "scatola", "rices": "riso",
          "cereals": "cereali", "breakfast cereals": "cereali", "flours": "farina", "olive oils": "olio",
          "chocolates": "cioccolato", "jams": "marmellata", "coffees": "caffè", "teas": "tè", "eggs": "uova",
          "meats": "carne", "poultries": "pollo", "fishes": "pesce", "hams": "prosciutto", "sausages": "salsiccia",
          "fresh vegetables": "verdure", "fruits": "frutta", "legumes": "legumi", "tomato sauces": "passata",
          "plant milks": "bevanda soia", "nuts": "frutta secca", "butters": "burro", "mozzarella": "mozzarella"}


def italian_categories(tags: list[str]) -> str:
    words = []
    for t in tags or []:
        k = t.split(":", 1)[-1].replace("-", " ").lower()
        words.append(OFF_IT.get(k, k))
    return " ".join(words)


def valid_barcode(code: str) -> bool:
    return bool(re.fullmatch(r"\d{8}|\d{12,14}", code or ""))


class Products:
    def __init__(self, store=None, http: httpx.AsyncClient | None = None):
        self.store = store
        self.http = http or httpx.AsyncClient(timeout=8, headers={"User-Agent": UA})

    async def lookup(self, code: str, household: str | None = None, today: date | None = None) -> dict:
        """{barcode, found, source(off|famiglia|none), name, brand, qty, unit, label, category, expires_estimate}."""
        today = today or date.today()
        code = re.sub(r"\D", "", code or "")
        if not valid_barcode(code):
            return {"barcode": code, "found": False, "source": "none", "error": "codice non valido"}
        # 1) nome dato dalla famiglia a questo codice
        if household and self.store is not None:
            mine = await self.store.cache_get(f"barcode:{household}:{code}", 10 * 365 * 86_400_000)
            if mine:
                return self._out(code, "famiglia", mine["name"], None, mine.get("qty"), mine.get("unit"), "", today)
        # 2) Open Food Facts (cache)
        key = f"off:{code}"
        data = await self.store.cache_get(key, 30 * 86_400_000) if self.store is not None else None
        if data is None:
            try:
                r = await self.http.get(OFF_URL.format(code=code), params={"fields": FIELDS}, headers={"User-Agent": UA})
                data = r.json() if r.status_code in (200, 404) else None
            except Exception as e:  # noqa: BLE001 - servizio esterno: mai bloccare lo scanner
                log.info("Open Food Facts non raggiungibile: %s", e)
                data = None
            if data is None:
                return {"barcode": code, "found": False, "source": "none", "error": "servizio non raggiungibile"}
            if self.store is not None:
                await self.store.cache_set(key, data)
        p = data.get("product") if data.get("status") == 1 else None
        if not p:
            return {"barcode": code, "found": False, "source": "none"}
        name = (p.get("product_name_it") or p.get("generic_name_it") or p.get("product_name") or "").strip()
        if not name:
            return {"barcode": code, "found": False, "source": "none"}
        qty, unit = parse_quantity(p.get("quantity"))
        if qty is None and p.get("product_quantity"):
            qty, unit = norm_unit(float(p["product_quantity"]), (p.get("product_quantity_unit") or "g").lower())
        brand = (p.get("brands") or "").split(",")[0].strip() or None
        cats = italian_categories(p.get("categories_tags") or [])
        return self._out(code, "off", name, brand, qty, unit, cats, today)

    @staticmethod
    def _out(code, source, name, brand, qty, unit, cats, today) -> dict:
        from .household import _cap, fmt_qty
        name = _cap(name)
        cat = category_of(name)
        if cat == "Altro" and cats:
            cat = category_of(cats)
        # "long life", "uht", "surgelati": la categoria aiuta la stima della scadenza
        extra = cats.replace("uht", " uht ").replace("frozen", " surgelati ")
        return {"barcode": code, "found": True, "source": source, "name": name, "brand": brand, "qty": qty,
                "unit": unit, "label": fmt_qty(qty, unit), "category": cat,
                "expires_estimate": estimate_expiry(name, today, extra),
                "shelf_days": shelf_life_days(name, extra)}

    async def remember(self, household: str, code: str, name: str, qty=None, unit=None) -> None:
        """Il nome scelto dalla famiglia per un codice (sostituisce quello di Open Food Facts o lo crea)."""
        if self.store is not None and valid_barcode(code) and name.strip():
            await self.store.cache_set(f"barcode:{household}:{code}", {"name": name.strip()[:80], "qty": qty,
                                                                       "unit": unit})

    async def aclose(self) -> None:
        await self.http.aclose()
