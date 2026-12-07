"""Il "deep web" che serve ad Alfred: banche dati che i motori di ricerca non leggono, e siti esplorati a fondo.

Banche dati (API pubbliche e gratuite, nessuna chiave):
- OpenAlex   — articoli scientifici di ogni disciplina (titolo, anno, abstract, link all'open access);
- arXiv      — preprint di fisica, matematica, informatica, ingegneria;
- PubMed     — letteratura medica e biomedica (titolo e abstract);
- leggi      — Normattiva, Gazzetta Ufficiale, EUR-Lex e siti istituzionali, via Tavily ristretto a quei domini.
Spider:
- Tavily Crawl — parte da un indirizzo, segue i link del sito fino a una profondità e legge le pagine pertinenti
  a un'istruzione ("trova tutto sul deep sleep"). Nessuno spider sul nostro server: lavora Tavily.

Tutto restituisce lo stesso formato `{"url", "title", "content", "kind"}` usato dalla ricerca approfondita.
Gli errori di una fonte non fermano le altre: si registrano e si va avanti.
"""
from __future__ import annotations

import logging
import os
import re
import xml.etree.ElementTree as ET
from typing import Any

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .paperwork import OFFICIAL_DOMAINS

log = logging.getLogger(__name__)

OPENALEX = "https://api.openalex.org/works"
ARXIV = "https://export.arxiv.org/api/query"
PUBMED_SEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
PUBMED_FETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
TAVILY_SEARCH = "https://api.tavily.com/search"
TAVILY_CRAWL = "https://api.tavily.com/crawl"
LAW_DOMAINS = list(dict.fromkeys(["normattiva.it", "gazzettaufficiale.it", "eur-lex.europa.eu", *OFFICIAL_DOMAINS]))
DATABASES = {
    "openalex": "articoli scientifici di ogni disciplina",
    "arxiv": "preprint di fisica, matematica, informatica, ingegneria",
    "pubmed": "medicina, salute, biologia, nutrizione",
    "leggi": "leggi e norme italiane ed europee, siti istituzionali",
}
PER_DB = 4
UA = {"User-Agent": "Alfred-family-butler/1.0 (ricerche personali)"}


def _mailto() -> dict:
    # OpenAlex chiede un contatto per il "polite pool" (più veloce e stabile): facoltativo
    m = os.getenv("OPENALEX_MAILTO", "")
    return {"mailto": m} if m else {}


def abstract_from_inverted(inv: dict | None) -> str:
    """OpenAlex dà l'abstract come indice invertito {parola: [posizioni]}: si ricompone il testo."""
    if not inv:
        return ""
    pos = {}
    for word, places in inv.items():
        for p in places:
            pos[p] = word
    return " ".join(pos[i] for i in sorted(pos))


async def openalex(client: httpx.AsyncClient, query: str, n: int = PER_DB) -> list[dict]:
    r = await client.get(OPENALEX, params={"search": query[:200], "per-page": n, **_mailto(),
                                           "select": "id,doi,title,publication_year,abstract_inverted_index,"
                                                     "open_access,primary_location,cited_by_count"})
    r.raise_for_status()
    out = []
    for w in r.json().get("results") or []:
        url = (w.get("open_access") or {}).get("oa_url") or (f"https://doi.org/{w['doi'].split('doi.org/')[-1]}"
                                                            if w.get("doi") else None) \
            or ((w.get("primary_location") or {}).get("landing_page_url")) or w.get("id")
        abstract = abstract_from_inverted(w.get("abstract_inverted_index"))
        if not url or not (w.get("title") or abstract):
            continue
        out.append({"url": url, "title": f"{w.get('title') or 'Articolo'} ({w.get('publication_year') or 's.d.'})",
                    "content": f"Citazioni: {w.get('cited_by_count', 0)}. Abstract: {abstract or 'non disponibile'}",
                    "kind": "openalex"})
    return out


async def arxiv(client: httpx.AsyncClient, query: str, n: int = PER_DB) -> list[dict]:
    words = " AND ".join(f"all:{w}" for w in re.findall(r"[\wÀ-ÿ-]{3,}", query)[:6]) or f"all:{query}"
    r = await client.get(ARXIV, params={"search_query": words, "max_results": n, "sortBy": "relevance"})
    r.raise_for_status()
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out = []
    for e in ET.fromstring(r.text).findall("a:entry", ns):
        url = (e.findtext("a:id", default="", namespaces=ns) or "").replace("http://", "https://")
        title = " ".join((e.findtext("a:title", default="", namespaces=ns) or "").split())
        summary = " ".join((e.findtext("a:summary", default="", namespaces=ns) or "").split())
        year = (e.findtext("a:published", default="", namespaces=ns) or "")[:4]
        if url and title:
            out.append({"url": url, "title": f"{title} (arXiv {year})", "content": f"Abstract: {summary}",
                        "kind": "arxiv"})
    return out


async def pubmed(client: httpx.AsyncClient, query: str, n: int = PER_DB) -> list[dict]:
    r = await client.get(PUBMED_SEARCH, params={"db": "pubmed", "term": query[:200], "retmode": "json",
                                                "retmax": n, "sort": "relevance"})
    r.raise_for_status()
    ids = (r.json().get("esearchresult") or {}).get("idlist") or []
    if not ids:
        return []
    f = await client.get(PUBMED_FETCH, params={"db": "pubmed", "id": ",".join(ids), "retmode": "xml"})
    f.raise_for_status()
    out = []
    for art in ET.fromstring(f.text).findall(".//PubmedArticle"):
        pmid = art.findtext(".//PMID") or ""
        title = "".join(art.find(".//ArticleTitle").itertext()) if art.find(".//ArticleTitle") is not None else ""
        abstract = " ".join("".join(a.itertext()) for a in art.findall(".//Abstract/AbstractText"))
        year = art.findtext(".//PubDate/Year") or ""
        if pmid and title:
            out.append({"url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", "title": f"{title.strip()} ({year})",
                        "content": f"Abstract: {' '.join(abstract.split()) or 'non disponibile'}", "kind": "pubmed"})
    return out


async def laws(client: httpx.AsyncClient, query: str, n: int = PER_DB, key: str | None = None) -> list[dict]:
    key = key or os.getenv("TAVILY_API_KEY", "")
    r = await client.post(TAVILY_SEARCH, headers={"Authorization": f"Bearer {key}"}, json={
        "query": query[:300], "search_depth": "advanced", "max_results": n, "include_raw_content": True,
        "include_domains": LAW_DOMAINS})
    r.raise_for_status()
    return [{"url": x["url"], "title": x.get("title") or x["url"],
             "content": x.get("raw_content") or x.get("content") or "", "kind": "leggi"}
            for x in r.json().get("results") or [] if (x.get("url") or "").startswith("https://")]


async def crawl(client: httpx.AsyncClient, url: str, instructions: str, key: str | None = None,
                max_depth: int = 2, limit: int = 20) -> list[dict]:
    """Spider di Tavily: segue i link del sito partendo da `url` e restituisce le pagine pertinenti."""
    key = key or os.getenv("TAVILY_API_KEY", "")
    r = await client.post(TAVILY_CRAWL, headers={"Authorization": f"Bearer {key}"}, json={
        "url": url, "instructions": instructions[:400], "max_depth": max(1, min(3, max_depth)),
        "max_breadth": 20, "limit": max(1, min(40, limit)), "extract_depth": "basic", "allow_external": False})
    r.raise_for_status()
    return [{"url": x["url"], "title": x.get("title") or x["url"], "content": x.get("raw_content") or "",
             "kind": "crawl"} for x in r.json().get("results") or [] if (x.get("url") or "").startswith("http")]


SEARCHERS = {"openalex": openalex, "arxiv": arxiv, "pubmed": pubmed, "leggi": laws}


async def search_databases(client: httpx.AsyncClient, databases: list[str], queries: list[str]) -> list[list[dict]]:
    """Ogni banca dati scelta con le prime due ricerche del piano. Ritorna una lista di risultati per chiamata."""
    import asyncio

    async def one(db, q):
        try:
            return await SEARCHERS[db](client, q)
        except Exception as e:  # noqa: BLE001
            log.warning("Banca dati %s, ricerca %r non riuscita: %s", db, q, e)
            return []

    jobs = [one(db, q) for db in databases if db in SEARCHERS for q in queries[:2]]
    return list(await asyncio.gather(*jobs)) if jobs else []


async def crawl_sites(client: httpx.AsyncClient, sites: list[dict]) -> list[list[dict]]:
    import asyncio

    async def one(s):
        try:
            return await crawl(client, s["url"], s.get("instructions") or "pagine pertinenti")
        except Exception as e:  # noqa: BLE001
            log.warning("Esplorazione di %s non riuscita: %s", s.get("url"), e)
            return []

    ok = [s for s in sites[:2] if isinstance(s, dict) and str(s.get("url", "")).startswith("http")]
    return list(await asyncio.gather(*(one(s) for s in ok))) if ok else []


# --------------------------------------------------------------------------- tool rapido
class CrawlInput(BaseModel):
    url: str = Field(description="Indirizzo di partenza (https://…), es. la documentazione di un produttore")
    instructions: str = Field(description="Cosa cercare nel sito, es. 'tutto sul deep sleep dell'ESP32-S3'")
    max_depth: int = Field(default=2, description="Quanti livelli di link seguire (1-3)")


@tool(args_schema=CrawlInput)
async def site_crawl(url: str, instructions: str, max_depth: int = 2) -> str:
    """Esplora un SITO preciso seguendo i suoi link (spider) e restituisce le pagine pertinenti con i link. Usalo
    quando la risposta sta su un sito noto (documentazione, comune, produttore) e la ricerca normale non basta.
    Riassumi e cita i link."""
    if not os.getenv("TAVILY_API_KEY"):
        return "Esplorazione non disponibile: manca TAVILY_API_KEY sul server."
    if not url.startswith("http"):
        url = "https://" + url
    try:
        async with httpx.AsyncClient(timeout=120, headers=UA) as client:
            pages = await crawl(client, url, instructions, max_depth=max_depth, limit=15)
    except httpx.HTTPError as e:
        return f"Esplorazione non riuscita ({type(e).__name__}): dillo all'utente."
    if not pages:
        return "Nessuna pagina pertinente trovata nel sito."
    return "Pagine trovate (cita i link):\n" + "\n".join(
        f"- {p['title']} {p['url']}\n  {' '.join(p['content'].split())[:600]}" for p in pages[:10])


def describe_databases() -> str:
    return "\n".join(f"- {k}: {v}" for k, v in DATABASES.items())


def as_dicts(results: list[list[dict]]) -> list[list[dict[str, Any]]]:
    return [[x for x in res if x.get("url")] for res in results]
