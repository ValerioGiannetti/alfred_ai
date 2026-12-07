"""Il sapere di Alfred, sempre con la fonte.

Due strumenti:
- `wiki_lookup`: Wikipedia in italiano (API pubblica, nessuna chiave). Per fatti stabili: storia, scienza, luoghi,
  persone, definizioni. Restituisce l'estratto e il link della voce.
- `web_search`: ricerca web (Tavily) per i fatti che cambiano. Con `area` restringe ai siti autorevoli del settore
  (salute, nutrizione, sport, leggi): il modello riassume quello che trova e cita i link, non risponde a memoria.

Nessun dato personale va nelle ricerche: le skill lo dicono e qui si taglia la query a 200 caratteri.
"""
from __future__ import annotations

import os
import re
from typing import Literal
from urllib.parse import quote, urlparse

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .paperwork import OFFICIAL_DOMAINS

WIKI_API = "https://it.wikipedia.org/w/api.php"
WIKI_SUMMARY = "https://it.wikipedia.org/api/rest_v1/page/summary/"
TAVILY_SEARCH = "https://api.tavily.com/search"
UA = {"User-Agent": "Alfred-family-butler/1.0 (uso personale)"}

# Siti autorevoli per area: istituzioni e società scientifiche, niente blog o e-commerce.
TRUSTED: dict[str, list[str]] = {
    "salute": ["salute.gov.it", "iss.it", "epicentro.iss.it", "aifa.gov.it", "who.int", "ecdc.europa.eu",
               "ema.europa.eu", "msdmanuals.com", "humanitas.it", "airc.it", "nhs.uk", "cdc.gov"],
    "nutrizione": ["crea.gov.it", "salute.gov.it", "iss.it", "efsa.europa.eu", "sinu.it", "who.int",
                   "fao.org", "nhs.uk", "hsph.harvard.edu"],
    "sport": ["acsm.org", "coni.it", "who.int", "nsca.com", "salute.gov.it", "iss.it", "nhs.uk"],
    "leggi": OFFICIAL_DOMAINS,
    # produttori, documentazione ufficiale e guide affermate (datasheet, schemi, librerie)
    "elettronica": ["espressif.com", "docs.espressif.com", "nordicsemi.com", "analog.com", "ti.com", "st.com",
                    "bosch-sensortec.com", "microchip.com", "infineon.com", "arduino.cc", "docs.arduino.cc",
                    "learn.adafruit.com", "adafruit.com", "sparkfun.com", "wiki.seeedstudio.com", "seeedstudio.com",
                    "randomnerdtutorials.com", "platformio.org", "docs.platformio.org", "developer.android.com",
                    "bluetooth.com", "github.com", "mouser.it", "digikey.it", "it.rs-online.com"],
}
Area = Literal["generale", "salute", "nutrizione", "sport", "leggi", "elettronica"]


def _clean(q: str) -> str:
    return " ".join((q or "").split())[:200]


def _strip_html(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s or "")


class WikiInput(BaseModel):
    query: str = Field(description="Argomento da cercare (es. 'Canberra', 'fotosintesi', 'Leonardo da Vinci')")


@tool(args_schema=WikiInput)
async def wiki_lookup(query: str) -> str:
    """Cerca su Wikipedia in italiano e restituisce l'estratto della voce più pertinente con il link. Usalo per
    fatti stabili (storia, scienza, geografia, persone, definizioni). Rispondi dall'estratto e cita il link; se
    l'estratto non risponde, dillo o usa web_search."""
    q = _clean(query)
    if not q:
        return "Query vuota."
    try:
        async with httpx.AsyncClient(timeout=15, headers=UA) as client:
            r = await client.get(WIKI_API, params={"action": "query", "list": "search", "srsearch": q,
                                                   "srlimit": 3, "format": "json", "utf8": 1})
            r.raise_for_status()
            hits = (r.json().get("query") or {}).get("search") or []
            if not hits:
                return f"Nessuna voce di Wikipedia per «{q}». Prova web_search o dillo all'utente."
            title = hits[0]["title"]
            s = await client.get(WIKI_SUMMARY + quote(title.replace(" ", "_"), safe=""))
            s.raise_for_status()
            data = s.json()
    except httpx.HTTPError as e:
        return f"Wikipedia non raggiungibile ({type(e).__name__}): dillo all'utente, non rispondere a memoria."
    return format_wiki(data, others=[h["title"] for h in hits[1:]])


def format_wiki(data: dict, others: list[str] | None = None) -> str:
    title = data.get("title") or "?"
    extract = " ".join((data.get("extract") or "").split())[:1500]
    url = ((data.get("content_urls") or {}).get("desktop") or {}).get("page") \
        or f"https://it.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
    out = f"Wikipedia — {title}\n{extract or '(voce senza estratto)'}\nFonte: {url}"
    if others:
        out += "\nAltre voci possibili: " + ", ".join(others)
    return out


class WebInput(BaseModel):
    query: str = Field(description="Cosa cercare, in italiano, senza dati personali dell'utente")
    area: Area = Field(default="generale", description="salute, nutrizione, sport o leggi = solo siti "
                                                        "istituzionali e scientifici; elettronica = produttori, "
                                                        "datasheet, documentazione e negozi di componenti; "
                                                        "generale = tutto il web")


@tool(args_schema=WebInput)
async def web_search(query: str, area: Area = "generale") -> str:
    """Cerca sul web informazioni aggiornate o specifiche (fatti recenti, prezzi, orari, regole in vigore). Con
    area salute/nutrizione/sport/leggi usa solo fonti autorevoli. Riassumi quello che trovi in poche righe e
    cita i link delle fonti usate; se i risultati non rispondono, dillo."""
    key = os.getenv("TAVILY_API_KEY", "")
    if not key:
        return ("Ricerca web non disponibile: manca TAVILY_API_KEY sul server. Dillo in una riga; per fatti "
                "stabili puoi usare wiki_lookup.")
    q = _clean(query)
    body: dict = {"query": q, "max_results": 6, "search_depth": "basic", "include_answer": False}
    if area in TRUSTED:
        body["include_domains"] = TRUSTED[area]
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(TAVILY_SEARCH, headers={"Authorization": f"Bearer {key}"}, json=body)
            r.raise_for_status()
            data = r.json()
    except httpx.HTTPError as e:
        return f"Ricerca non riuscita ({type(e).__name__}): dillo all'utente, senza inventare."
    return format_web(data.get("results") or [], area)


def format_web(results: list[dict], area: str = "generale") -> str:
    lines, seen = [], set()
    for x in results:
        url = x.get("url") or ""
        title = _strip_html(x.get("title") or "").strip()
        if not url.startswith("https://") or url in seen:
            continue
        seen.add(url)
        host = (urlparse(url).hostname or "").removeprefix("www.")
        snippet = " ".join(_strip_html(x.get("content") or "").split())[:400]
        lines.append(f"- {title or host} ({host}) {url}\n  {snippet}")
    if not lines:
        where = "" if area == "generale" else f" tra le fonti autorevoli ({area})"
        return f"Nessun risultato utile{where}. Dillo all'utente invece di rispondere a memoria."
    return "Risultati (cita i link che usi):\n" + "\n".join(lines[:6])


KNOWLEDGE_TOOLS = [wiki_lookup, web_search]
