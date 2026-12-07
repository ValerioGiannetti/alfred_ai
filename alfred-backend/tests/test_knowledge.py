import asyncio
from pathlib import Path

import httpx

from alfred_agents import knowledge as kn
from alfred_agents.skills import SkillRegistry
from alfred_agents.tools import build_tools

ROOT = Path(__file__).resolve().parents[1]


def test_format_wiki_con_link():
    out = kn.format_wiki({"title": "Canberra", "extract": "Canberra è la capitale  dell'Australia.",
                          "content_urls": {"desktop": {"page": "https://it.wikipedia.org/wiki/Canberra"}}},
                         others=["Territorio della Capitale Australiana"])
    assert "Canberra è la capitale dell'Australia." in out
    assert "Fonte: https://it.wikipedia.org/wiki/Canberra" in out and "Altre voci" in out


def test_format_web_filtra_e_cita():
    res = [{"url": "https://www.iss.it/x", "title": "<b>Vitamina D</b>", "content": "testo"},
           {"url": "https://www.iss.it/x", "title": "doppione"},
           {"url": "http://insicuro.it", "title": "no"}]
    out = kn.format_web(res, "salute")
    assert out.count("https://") == 1 and "Vitamina D (iss.it)" in out and "<b>" not in out
    assert "Nessun risultato utile tra le fonti autorevoli (salute)" in kn.format_web([], "salute")


def test_web_search_senza_chiave(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    out = asyncio.run(kn.web_search.ainvoke({"query": "x"}))
    assert "TAVILY_API_KEY" in out


def test_web_search_aree_autorevoli(monkeypatch):
    sent = {}

    class Client:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): ...
        async def post(self, url, headers=None, json=None):
            sent.update(json)
            return httpx.Response(200, json={"results": []}, request=httpx.Request("POST", url))

    monkeypatch.setenv("TAVILY_API_KEY", "k")
    monkeypatch.setattr(kn.httpx, "AsyncClient", Client)
    asyncio.run(kn.web_search.ainvoke({"query": "  vitamina D  " + "x" * 300, "area": "nutrizione"}))
    assert "efsa.europa.eu" in sent["include_domains"] and len(sent["query"]) == 200
    sent.clear()
    asyncio.run(kn.web_search.ainvoke({"query": "prezzo benzina"}))
    assert "include_domains" not in sent


def test_wiki_lookup_cerca_poi_riassunto(monkeypatch):
    calls = []

    class Client:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): ...
        async def get(self, url, params=None):
            calls.append(url)
            req = httpx.Request("GET", url)
            if params:
                return httpx.Response(200, json={"query": {"search": [{"title": "Canberra"}]}}, request=req)
            return httpx.Response(200, json={"title": "Canberra", "extract": "Capitale dell'Australia."},
                                  request=req)

    monkeypatch.setattr(kn.httpx, "AsyncClient", Client)
    out = asyncio.run(kn.wiki_lookup.ainvoke({"query": "capitale Australia"}))
    assert calls[1].endswith("/page/summary/Canberra") and "Capitale dell'Australia." in out
    assert "https://it.wikipedia.org/wiki/Canberra" in out


def test_tool_del_sapere_assegnati():
    tools = build_tools(SkillRegistry(ROOT / "skills"))
    names = {k: {t.name for t in v} for k, v in tools.items()}
    assert {"wiki_lookup", "web_search", "news_today"} <= names["alfred"]
    assert {"wiki_lookup", "web_search"} <= names["istruzione"]
    assert "web_search" in names["nutritionist"] and "web_search" in names["personal_trainer"]
    assert "web_search" not in names.get("comunicazioni", set())        # la posta resta fuori dal web
