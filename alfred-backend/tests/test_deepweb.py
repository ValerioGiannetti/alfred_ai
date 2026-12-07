"""Deep web: banche dati (OpenAlex, arXiv, PubMed, leggi), spider di Tavily e ricerca approfondita in modalità deep."""
from __future__ import annotations

import json
from types import SimpleNamespace

import httpx

from alfred_agents import deepweb as dw
from alfred_agents import research as rs

ARXIV_XML = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>http://arxiv.org/abs/2401.00001v1</id><published>2024-01-02T00:00:00Z</published>
<title>Low power  PPG sensing</title><summary>We measure heart rate
 with 1 mW.</summary></entry></feed>"""
PUBMED_XML = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123</PMID><Article>
<ArticleTitle>Vitamin D in <i>winter</i></ArticleTitle><Abstract><AbstractText Label="A">Levels drop.</AbstractText>
<AbstractText>Supplements help.</AbstractText></Abstract><Journal><JournalIssue><PubDate><Year>2023</Year></PubDate>
</JournalIssue></Journal></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""


class FakeClient:
    """Risponde in base all'indirizzo, come farebbero le API vere."""
    def __init__(self):
        self.calls = []

    async def __aenter__(self): return self
    async def __aexit__(self, *a): ...

    def _resp(self, url, body):
        req = httpx.Request("GET", url)
        if isinstance(body, str):
            return httpx.Response(200, text=body, request=req)
        return httpx.Response(200, json=body, request=req)

    async def get(self, url, params=None):
        self.calls.append(("GET", url, params))
        if url == dw.OPENALEX:
            return self._resp(url, {"results": [{
                "id": "https://openalex.org/W1", "doi": "https://doi.org/10.1/abc", "title": "Heat pumps in Europe",
                "publication_year": 2025, "cited_by_count": 12,
                "abstract_inverted_index": {"Heat": [0], "pumps": [1], "save": [2], "energy": [3]},
                "open_access": {"oa_url": None}, "primary_location": {}}]})
        if url == dw.ARXIV:
            return self._resp(url, ARXIV_XML)
        if url == dw.PUBMED_SEARCH:
            return self._resp(url, {"esearchresult": {"idlist": ["123"]}})
        if url == dw.PUBMED_FETCH:
            return self._resp(url, PUBMED_XML)
        raise AssertionError(url)

    async def post(self, url, headers=None, json=None):
        self.calls.append(("POST", url, json))
        if url == dw.TAVILY_CRAWL:
            return self._resp(url, {"results": [{"url": "https://docs.espressif.com/sleep", "raw_content": "deep sleep"}]})
        if url == dw.TAVILY_SEARCH and json.get("include_domains"):
            return self._resp(url, {"results": [{"url": "https://www.normattiva.it/x", "title": "Legge",
                                                 "raw_content": "art. 1"}]})
        return self._resp(url, {"results": [{"url": "https://web.it/a", "title": "Pagina web",
                                             "raw_content": "testo"}]})


async def test_banche_dati():
    c = FakeClient()
    oa = await dw.openalex(c, "heat pumps")
    assert oa[0]["url"] == "https://doi.org/10.1/abc" and "Heat pumps save energy" in oa[0]["content"]
    assert oa[0]["title"] == "Heat pumps in Europe (2025)"
    ax = await dw.arxiv(c, "PPG low power")
    assert ax[0]["url"] == "https://arxiv.org/abs/2401.00001v1" and "1 mW" in ax[0]["content"]
    assert c.calls[-1][2]["search_query"] == "all:PPG AND all:low AND all:power"
    pm = await dw.pubmed(c, "vitamin D winter")
    assert pm[0]["url"] == "https://pubmed.ncbi.nlm.nih.gov/123/" and pm[0]["title"] == "Vitamin D in winter (2023)"
    assert "Levels drop. Supplements help." in pm[0]["content"]
    lw = await dw.laws(c, "bonus casa", key="k")
    assert lw[0]["kind"] == "leggi" and "normattiva.it" in c.calls[-1][2]["include_domains"]
    cr = await dw.crawl(c, "https://docs.espressif.com", "deep sleep", key="k", max_depth=9, limit=99)
    assert cr[0]["kind"] == "crawl" and c.calls[-1][2]["max_depth"] == 3 and c.calls[-1][2]["limit"] == 40


async def test_una_banca_dati_giu_non_ferma_le_altre():
    class Half(FakeClient):
        async def get(self, url, params=None):
            if url == dw.ARXIV:
                raise httpx.ConnectError("giù")
            return await super().get(url, params)
    res = await dw.search_databases(Half(), ["arxiv", "openalex", "inesistente"], ["q1", "q2", "q3"])
    assert [len(r) for r in res] == [0, 0, 1, 1]       # arxiv ×2 vuoti, openalex ×2 ok, inesistente ignorata


class DeepLLM:
    async def ainvoke(self, msgs):
        system, user = msgs[0].content, msgs[1].content
        if "deep web" in system:
            out = json.dumps({"title": "Pompe di calore", "queries": ["heat pumps efficiency", "pompe di calore"],
                              "databases": ["openalex", "leggi", "boh"],
                              "sites": [{"url": "https://docs.espressif.com", "instructions": "x"}]})
        elif system.startswith("Leggi le pagine"):
            import re
            out = "\n".join(f"- fatto [{n}]" for n in re.findall(r"=== \[(\d+)\]", user))
        elif system.startswith("Ecco la domanda"):
            out = json.dumps({"queries": []})
        else:
            out = "# Rapporto\n**In breve:** sì [1][2].\n\n## A\nstudio [1], legge [2], sito [3], web [4]."
        return SimpleNamespace(content=out)


async def test_ricerca_in_modalita_deep_web():
    client = FakeClient()
    phases = []

    async def progress(p):
        phases.append(p)

    res = await rs.DeepResearcher(DeepLLM(), "k", lambda: client).run("Conviene?", "normale", progress, deep_web=True)
    kinds = [s.kind for s in res.sources]
    assert kinds[0] == "openalex" and "leggi" in kinds and "crawl" in kinds and kinds[-1] == "web"
    assert "consulto le banche dati (openalex, leggi)" in phases and "esploro docs.espressif.com" in phases
    assert "— studio · OpenAlex" in res.report and "— fonte ufficiale" in res.report and "— sito esplorato" in res.report
    # senza deep web: nessuna banca dati, nessuno spider
    client2 = FakeClient()
    llm = DeepLLM()
    await rs.DeepResearcher(llm, "k", lambda: client2).run("Conviene?", "rapida")
    assert all(c[1] == dw.TAVILY_SEARCH for c in client2.calls)


async def test_tool_esplora_sito(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "k")
    monkeypatch.setattr(dw.httpx, "AsyncClient", lambda **kw: FakeClient())
    out = await dw.site_crawl.ainvoke({"url": "docs.espressif.com", "instructions": "deep sleep"})
    assert "https://docs.espressif.com/sleep" in out
    monkeypatch.delenv("TAVILY_API_KEY")
    assert "TAVILY_API_KEY" in await dw.site_crawl.ainvoke({"url": "x", "instructions": "y"})


async def test_archivio_e_app_con_deep_web(tmp_path):
    from alfred_agents.store import Store
    s = await Store(str(tmp_path / "a.db")).open()
    st = rs.ResearchStore(s.db)
    await st.setup()
    rid = await st.create("u", "q", "normale", False, None, deep_web=True)
    r = await st.get("u", rid)
    assert r["deep_web"] is True and rs.ResearchStore.app_item(r)["deepWeb"] is True
    await s.close()
