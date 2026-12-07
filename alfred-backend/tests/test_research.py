"""Ricerche approfondite: ciclo piano → cerca → leggi → rifletti → scrivi, limiti, consegna e file sul server."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from alfred_agents import research as rs
from alfred_agents.store import Store

UID = "fam_valerio"


class FakeLLM:
    def __init__(self, extra=True):
        self.calls, self.extra = [], extra

    async def ainvoke(self, msgs):
        system, user = msgs[0].content, msgs[1].content
        self.calls.append(system[:20])
        if system.startswith("Sei il ricercatore"):
            out = json.dumps({"title": "Pompe di calore", "queries": ["pompe di calore costi", "pompe di calore COP"]})
        elif system.startswith("Leggi le pagine"):
            nums = sorted({int(x) for x in __import__("re").findall(r"=== \[(\d+)\]", user)})
            out = "\n".join(f"- fatto dalla pagina [{n}]" for n in nums)
        elif system.startswith("Ecco la domanda"):
            out = json.dumps({"queries": ["incentivi pompe di calore 2027"] if self.extra else []})
        else:
            out = ("# Pompe di calore in casa\n**In breve:** convengono con un buon isolamento [1][3].\n\n"
                   "## Costi\nTra 8.000 e 15.000 euro [2].\n\n## Fonti\n1. fonte inventata dal modello")
        return SimpleNamespace(content=out)


def fake_http(results_by_query):
    sent = []

    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): ...
        async def post(self, url, headers=None, json=None):
            sent.append(json)
            res = results_by_query.get(json["query"], [])
            return httpx.Response(200, json={"results": res}, request=httpx.Request("POST", url))
    return (lambda: Client()), sent


def page(n, host="esempio.it"):
    return {"url": f"https://{host}/p{n}", "title": f"Pagina {n}", "raw_content": f"contenuto {n} " * 50}


async def test_ciclo_completo_con_approfondimento():
    http, sent = fake_http({"pompe di calore costi": [page(1), page(2)],
                            "pompe di calore COP": [page(2), page(3)],          # p2 doppione: tolto
                            "incentivi pompe di calore 2027": [page(4)]})
    llm = FakeLLM()
    phases = []

    async def progress(p):
        phases.append(p)

    res = await rs.DeepResearcher(llm, "k", http).run("Conviene una pompa di calore?", "normale", progress, "05/12/2026")
    assert [s.url for s in res.sources] == ["https://esempio.it/p1", "https://esempio.it/p2", "https://esempio.it/p3"]
    assert res.title == "Pompe di calore in casa"
    assert "fonte inventata" not in res.report                           # le fonti le aggiunge il codice
    assert res.report.rstrip().endswith("3. [Pagina 3](https://esempio.it/p3)")
    assert "[Pagina 4]" not in res.report                                # letta ma non citata: fuori dall'elenco
    assert sent[0]["search_depth"] == "advanced" and sent[0]["include_raw_content"] is True
    assert phases[0] == "preparo il piano" and "approfondisco (1 ricerche)" in phases
    assert phases[-1] == "scrivo il rapporto"
    assert rs.summary_of(res.report) == "convengono con un buon isolamento ."


async def test_rapida_senza_secondo_giro_e_senza_chiave():
    http, _ = fake_http({"pompe di calore costi": [page(1)], "pompe di calore COP": []})
    llm = FakeLLM()
    await rs.DeepResearcher(llm, "k", http).run("x", "rapida")
    assert not any(c.startswith("Ecco la domanda") for c in llm.calls)
    with pytest.raises(RuntimeError, match="TAVILY_API_KEY"):
        await rs.DeepResearcher(llm, "", http).run("x")
    http, _ = fake_http({})
    with pytest.raises(RuntimeError, match="Nessun risultato"):
        await rs.DeepResearcher(FakeLLM(), "k", http).run("x")


@pytest.fixture
async def store(tmp_path):
    s = await Store(str(tmp_path / "a.db")).open()
    st = rs.ResearchStore(s.db)
    await st.setup()
    yield st
    await s.close()


async def test_runner_limiti_e_consegna(store):
    delivered = []

    async def deliver(uid, r):
        delivered.append(r)

    gate = asyncio.Event()

    class SlowResearcher:
        async def run(self, q, depth, progress=None, today=None):
            await progress("cerco sul web")
            await gate.wait()
            return rs.ResearchResult("Titolo", "# Titolo\n**In breve:** ok [1].\n\n## Fonti\n1. [a](https://a.it)",
                                     [rs.Source(1, "https://a.it", "a", "")])

    runner = rs.ResearchRunner(store, SlowResearcher(), deliver, max_per_day=2)
    rid, msg = await runner.start(UID, "domanda", "normale", True, None, 0)
    await asyncio.sleep(0)
    busy, msg2 = await runner.start(UID, "altra", "normale", False, None, 0)
    assert busy is None and "già una ricerca in corso" in msg2
    assert (await store.get(UID, rid))["phase"] == "cerco sul web"
    gate.set()
    await runner.tasks[rid]
    r = delivered[0]
    assert r["status"] == "done" and r["summary"] == "ok ." and r["save_file"] and r["sources"][0]["url"] == "https://a.it"
    rid2, _ = await runner.start(UID, "seconda", "rapida", False, None, 0)
    await runner.tasks[rid2]
    none, msg3 = await runner.start(UID, "terza", "rapida", False, None, 0)
    assert none is None and "già fatto 2" in msg3


async def test_ricerca_fallita_e_riavvio(store):
    delivered = []

    async def deliver(uid, r):
        delivered.append(r)

    class Broken:
        async def run(self, *a, **k):
            raise RuntimeError("Tavily giù")

    runner = rs.ResearchRunner(store, Broken(), deliver)
    rid, _ = await runner.start(UID, "x", "normale", False, None, 0)
    await runner.tasks[rid]
    assert delivered[0]["status"] == "failed" and delivered[0]["error"] == "Tavily giù"
    rid2 = await store.create(UID, "rimasta a metà", "normale", False, None)
    await store.setup()                                    # riavvio del server
    assert (await store.get(UID, rid2))["status"] == "failed"


async def test_consegna_con_file_sul_server(store, tmp_path):
    from alfred_agents.service import AlfredService
    pushes, sent, history = [], [], []

    async def push(uid, title, body, tag="", dest=""):
        pushes.append((title, body, dest))
        return True

    async def broadcast(uid, env):
        sent.append(env)

    async def aupdate_state(cfg, upd, as_node=None):
        history.append(upd["messages"][0].content)

    rid = await store.create(UID, "Conviene una pompa di calore?", "normale", True, None)
    await store.update(rid, status="done", title="Pompe di calore", summary="Sì, con isolamento.",
                       report="# Pompe di calore\nTesto [1]", sources=json.dumps([{"n": 1, "url": "https://a.it"}]),
                       finished=1764950400000)
    svc = SimpleNamespace(researches=store, files_root=tmp_path / "progetti", projects=None, push=push,
                          hub=SimpleNamespace(broadcast=broadcast), graph=SimpleNamespace(aupdate_state=aupdate_state))
    svc.save_research_file = lambda uid, r: AlfredService.save_research_file(svc, uid, r)
    await AlfredService.deliver_research(svc, UID, await store.get(UID, rid))
    files = list((tmp_path / "progetti" / UID / "ricerche").glob("*.md"))
    assert len(files) == 1 and files[0].name.endswith("-pompe-di-calore.md")
    assert files[0].read_text() == "# Pompe di calore\nTesto [1]"
    r = await store.get(UID, rid)
    assert r["file_path"] == f"progetti/{UID}/ricerche/{files[0].name}"
    assert pushes[0][0] == "🔎 Pompe di calore" and "salvata in progetti/" in pushes[0][1]
    assert sent[0]["type"] == "research.card" and sent[0]["payload"]["filePath"] == r["file_path"]
    assert history[0].startswith("Ricerca pronta: Pompe di calore") and "Testo [1]" in history[0]


async def test_tool_avvio(store):
    from alfred_agents.tools import Turn, current_turn
    started = []

    class R:
        async def start(self, uid, q, depth, save, pid, day, deep_web=False):
            started.append((uid, q, depth, save, pid, deep_web))
            return 7, "ok"

    rs.configure(R())
    tok = current_turn.set(Turn(user_id=UID, tz="Europe/Rome", user_text="ricerca approfondita"))
    try:
        out = await rs.deep_research.ainvoke({"question": "auto elettriche usate", "depth": "boh", "save_file": True})
    finally:
        current_turn.reset(tok)
        rs.configure(None)
    assert started == [(UID, "auto elettriche usate", "normale", True, None, False)]
    assert "Ricerca avviata (id 7, normale)" in out and "salvo come file sul server" in out


async def test_messaggi_dell_app(store, tmp_path):
    from alfred_agents.service import AlfredService
    sent, out = [], []

    async def broadcast(uid, env):
        sent.append(env)

    async def send(env):
        out.append(env)

    rid = await store.create(UID, "domanda", "normale", False, None)
    await store.update(rid, status="done", title="Titolo", report="# Titolo", finished=1764950400000)
    svc = SimpleNamespace(researches=store, files_root=tmp_path, projects=None, hub=SimpleNamespace(broadcast=broadcast))
    svc.save_research_file = lambda uid, r: AlfredService.save_research_file(svc, uid, r)
    conn = SimpleNamespace(user=SimpleNamespace(id=UID), send=send)
    await AlfredService.on_research(svc, conn, {"type": "research.request", "payload": {}})
    assert out[-1]["type"] == "research.list" and out[-1]["payload"]["researches"][0]["title"] == "Titolo"
    await AlfredService.on_research(svc, conn, {"type": "research.get", "payload": {"id": rid}})
    assert out[-1]["payload"]["report"] == "# Titolo"
    await AlfredService.on_research(svc, conn, {"type": "research.update", "payload": {"id": rid, "op": "save"}})
    assert sent[-1]["payload"]["filePath"].startswith(f"progetti/{UID}/ricerche/")
    await AlfredService.on_research(svc, conn, {"type": "research.update", "payload": {"id": rid, "op": "delete"}})
    assert sent[-1]["payload"]["researches"] == []
    await AlfredService.on_research(svc, conn, {"type": "research.get", "payload": {"id": "x"}})
    assert out[-1]["payload"]["code"] == "bad_request"
