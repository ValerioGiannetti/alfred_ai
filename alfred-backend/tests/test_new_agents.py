"""Tutor (ripasso Leitner), Pratiche (solo fonti ufficiali), DevOps (Docker via proxy, GitHub, allarmi)."""
from __future__ import annotations

import json
import struct
from datetime import date, timedelta

import httpx
import pytest

from alfred_agents import devops as dv
from alfred_agents import paperwork as pw
from alfred_agents import study as st
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn

TODAY = date.today()


@pytest.fixture
async def turn(tmp_path):
    store = await Store(str(tmp_path / "n.db")).open()
    tok = current_turn.set(Turn(user_id="fam_v", profile={}, household="fam", tz="Europe/Rome"))
    yield store
    current_turn.reset(tok)
    await store.close()


# --------------------------------------------------------------------------- Tutor
async def test_percorso_e_ripasso(turn):
    study = st.Study(turn.db)
    await study.setup()
    st.configure(study)
    out = await st.study_path_create.ainvoke({"subject": "Flutter e Dart", "goal": "pubblicare un'app",
                                              "topics": ["Sintassi Dart", "Widget", "Stato"]})
    assert "id=1" in out
    assert "2 schede" in await st.study_cards_add.ainvoke({"path_id": 1, "cards": [
        {"front": "Parola chiave per una variabile immutabile a runtime?", "back": "final"},
        {"front": "Widget senza stato?", "back": "StatelessWidget"},
        {"front": "widget senza stato?", "back": "doppione"}]})
    due = await st.study_due.ainvoke({})
    assert "2 schede" in due and "R (nascosta): final" in due
    await st.study_review.ainvoke({"card_id": 1, "correct": True})
    res = await st.study_review.ainvoke({"card_id": 2, "correct": False})
    assert (TODAY + timedelta(days=1)).isoformat() in res
    c = await study.review("fam_v", 1, True, TODAY)          # seconda risposta giusta: scatola 3, tra 4 giorni
    assert c == {"box": 3, "due": (TODAY + timedelta(days=4)).isoformat()}
    assert await study.review("altro", 1, True, TODAY) is None  # le schede sono personali
    await st.study_topic_update.ainvoke({"path_id": 1, "topic_idx": 1, "status": "done"})
    paths = await study.paths("fam_v")
    assert [t["status"] for t in paths[0]["topics"]] == ["done", "doing", "todo"]
    b = await study.briefing("fam_v", TODAY + timedelta(days=1))
    assert b["due"] == {"Flutter e Dart": 1} and b["doing"] == [("Flutter e Dart", "Widget")]


# --------------------------------------------------------------------------- Pratiche
async def test_solo_fonti_ufficiali(turn, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "k")
    sent = {}

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        sent.update(body)
        if req.url.path == "/search":
            return httpx.Response(200, json={"results": [
                {"title": "Diritto di recesso", "url": "https://www.normattiva.it/art52", "content": "14 giorni"},
                {"title": "Blog a caso", "url": "https://blog.example.com/recesso", "content": "inventato"}]})
        return httpx.Response(200, json={"results": [{"raw_content": "Art. 52 testo"}]})
    pw.configure(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    try:
        out = await pw.official_search.ainvoke({"query": "recesso acquisti online"})
        assert "normattiva.it" in out and "blog.example.com" not in out
        assert "agenziaentrate.gov.it" in sent["include_domains"]
        assert "Posso leggere solo" in await pw.official_read.ainvoke({"url": "https://blog.example.com/x"})
        assert "Art. 52" in await pw.official_read.ainvoke({"url": "https://www.normattiva.it/art52"})
        assert "Posso leggere solo" in await pw.official_read.ainvoke({"url": "http://www.normattiva.it/x"})
    finally:
        pw.configure(None)
    monkeypatch.setenv("TAVILY_API_KEY", "")
    assert "non configurata" in await pw.official_search.ainvoke({"query": "x"})


# --------------------------------------------------------------------------- DevOps
def frame(text: str, stream: int = 1) -> bytes:
    b = text.encode()
    return bytes([stream, 0, 0, 0]) + struct.pack(">I", len(b)) + b


def docker_mock(restarted: list):
    caddy_log = "\n".join(json.dumps({"request": {"client_ip": ip, "uri": uri}, "status": status}) for ip, uri, status in [
        ("34.151.115.47", "/.env", 0), ("34.151.115.47", "/.git/config", 0), ("1.2.3.4", "/ws/agent", 101)])

    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/containers/json":
            return httpx.Response(200, json=[
                {"Id": "a" * 64, "Names": ["/alfred_backend"], "Image": "valeriogiannetti/alfred_backend:2.13",
                 "State": "running", "Status": "Up 2 hours (healthy)"},
                {"Id": "b" * 64, "Names": ["/practiko-api"], "Image": "practiko", "State": "exited",
                 "Status": "Exited (137) 5 minutes ago"},
                {"Id": "c" * 64, "Names": ["/caddy"], "Image": "caddy:2", "State": "running", "Status": "Up 3 days"}])
        if p.endswith("/stats"):
            return httpx.Response(200, json={"memory_stats": {"usage": 300 * 1024 ** 2, "limit": 4 * 1024 ** 3,
                                                              "stats": {"inactive_file": 0}}})
        if p == f"/containers/{'b' * 12}/logs":
            return httpx.Response(200, content=frame("avvio\n") + frame("ERROR: database locked\n", 2))
        if p == f"/containers/{'c' * 12}/logs":
            return httpx.Response(200, content=frame(caddy_log + "\n"))
        if p.endswith("/restart") and req.method == "POST":
            restarted.append(p)
            return httpx.Response(204)
        return httpx.Response(404)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def github_mock():
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer gh"
        p, q = req.url.path, req.url.params.get("q", "")
        if p == "/user":
            return httpx.Response(200, json={"login": "vgiannetti"})
        if p == "/search/issues":
            items = [{"title": "Fix login", "repository_url": "https://api.github.com/repos/v/practiko",
                      "html_url": "https://github.com/v/practiko/pull/7", "number": 7}] if "is:pr" in q else []
            return httpx.Response(200, json={"items": items})
        if p.endswith("/actions/runs"):
            return httpx.Response(200, json={"workflow_runs": [
                {"name": "CI", "head_branch": "main", "status": "completed", "conclusion": "failure",
                 "updated_at": "2026-12-01T10:00:00Z", "html_url": "https://github.com/v/practiko/actions/runs/1"},
                {"name": "CI", "head_branch": "main", "status": "completed", "conclusion": "success"}]})
        return httpx.Response(404)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture
def devops(monkeypatch):
    monkeypatch.setenv("DEVOPS_ADMINS", "fam/v")
    monkeypatch.setenv("DEVOPS_ALLOW_RESTART", "true")
    restarted: list = []
    d = dv.DevOps(dv.Docker("tcp://proxy:2375", http=docker_mock(restarted)),
                  dv.GitHub("gh", ["v/practiko"], http=github_mock()))
    dv.configure(d)
    yield d, restarted
    dv.configure(None)


async def test_server_log_traffico_github(turn, devops):
    d, _ = devops
    out = await dv.server_status.ainvoke({})
    assert "alfred_backend: Up 2 hours (healthy) · RAM 300 MB" in out and "practiko-api è fermo" in out
    logs = await dv.container_logs.ainvoke({"container": "practiko"})
    assert "database locked" in logs and "avvio" not in logs
    traffic = await dv.rejected_requests.ainvoke({})
    assert "2 richieste respinte" in traffic and "34.151.115.47 (2)" in traffic and "/.env" in traffic
    gh = await dv.github_overview.ainvoke({})
    assert "PR da revisionare: 1" in gh and "v/practiko · CI (main)" in gh


async def test_allarmi_una_volta_sola_e_riservati(turn, devops):
    d, _ = devops
    sent = []

    async def notify(uid, title, body):
        sent.append((uid, title))
    d.notify = notify
    new, _ = await d.check()
    assert any("practiko-api" in p for p in new) and sent and sent[0][0] == "fam_v"
    n = len(sent)
    await d.check()
    assert len(sent) == n                                   # stesso problema: nessun nuovo avviso
    tok = current_turn.set(Turn(user_id="fam_anna", profile={}))
    try:
        assert "riservate" in await dv.server_status.ainvoke({})
    finally:
        current_turn.reset(tok)


async def test_riavvio_con_conferma(turn, devops):
    from alfred_agents import assistant_tools as at
    from alfred_agents.actions import ActionManager
    d, restarted = devops
    actions = ActionManager()
    at.configure(actions=actions)
    t = Turn(user_id="fam_v", profile={})
    tok = current_turn.set(t)
    try:
        out = await dv.propose_container_restart.ainvoke({"container": "practiko"})
        assert "conferma" in out and not restarted
        _, res = await actions.confirm(t.proposals[0]["payload"]["proposalId"], "fam_v", True)
        assert res["status"] == "done" and restarted == [f"/containers/{'b' * 12}/restart"]
    finally:
        current_turn.reset(tok)


def test_demux_e_certificati():
    assert dv.demux(frame("a\n") + frame("b\n", 2)) == "a\nb\n"
    assert dv.demux(b"testo semplice") == "testo semplice"
    assert dv.error_lines("ok\nTraceback x\nfine") == ["Traceback x"]


# --------------------------------------------------------------------------- schermata Studio (WebSocket)
def test_studio_via_websocket(tmp_path):
    from contextlib import asynccontextmanager
    from pathlib import Path
    from fastapi.testclient import TestClient
    from langgraph.checkpoint.memory import InMemorySaver
    import rest_new
    from alfred_agents.auth import Authenticator, token_hash
    from alfred_agents.config import Settings
    from alfred_agents.graph import build_graph
    from alfred_agents.service import AlfredService
    from alfred_agents.skills import SkillRegistry
    from alfred_agents.tools import build_tools
    from alfred_concierge import BookingManager, ConciergeHandler, HandoffProvider
    from test_backend import FakeAnalyzer, FakeBrain, FakeConciergeService, FakeMemory, connect, send
    root = Path(__file__).resolve().parent.parent

    @asynccontextmanager
    async def services():
        settings = Settings(db_path=str(tmp_path / "a.db"), checkpoint_db=str(tmp_path / "c.db"),
                            skills_dir=root / "skills", users=f"{token_hash('t')}=fam/v")
        store = await Store(settings.db_path).open()
        study = st.Study(store.db)
        await study.setup()
        pid = await study.create("fam_v", "Inglese", "B2", None, None, 20, ["Present perfect", "Phrasal verbs"])
        await study.add_cards("fam_v", pid, [("to give up", "rinunciare"), ("to look after", "badare a")], TODAY)
        registry = SkillRegistry(settings.skills_dir)
        concierge = ConciergeHandler(FakeConciergeService(), BookingManager([HandoffProvider()]))
        build_tools(registry, concierge, study=study)
        graph = build_graph(FakeBrain(), registry, history_kept=8, checkpointer=InMemorySaver())
        yield Authenticator(settings.users), AlfredService(settings, store, FakeMemory(), registry, FakeBrain(), graph,
                                                           concierge, FakeAnalyzer(), study=study)
        await store.close()

    def next_of(ws, type_):
        for _ in range(20):
            f = ws.receive_json()
            if f["type"] == type_:
                return f
        raise AssertionError(type_)

    with TestClient(rest_new.create_app(services)) as client, connect(client, "t") as ws:
        send(ws, "study.request", {})
        data = next_of(ws, "study.data")["payload"]
        assert data["paths"][0]["subject"] == "Inglese" and data["paths"][0]["due"] == 2 and len(data["due"]) == 2
        c1, c2 = data["due"]
        send(ws, "study.update", {"op": "review", "cardId": c1["id"], "correct": True})
        send(ws, "study.update", {"op": "review", "cardId": c2["id"], "correct": False, "finished": True})
        data = next_of(ws, "study.data")["payload"]
        assert data["due"] == [] and data["paths"][0]["next_review"] == (TODAY + timedelta(days=1)).isoformat()
        send(ws, "study.update", {"op": "topic", "pathId": 1, "idx": 1, "status": "done"})
        topics = next_of(ws, "study.data")["payload"]["paths"][0]["topics"]
        assert [t["status"] for t in topics] == ["done", "doing"]
        send(ws, "study.update", {"op": "topic", "pathId": 1, "idx": 1, "status": "boh"})
        assert next_of(ws, "error")["payload"]["code"] == "not_found"


async def test_studio_eliminare_tappa_scheda_e_percorso(tmp_path):
    import aiosqlite
    from datetime import date
    from alfred_agents.study import Study
    db = await aiosqlite.connect(str(tmp_path / "s.db"))
    st = Study(db)
    await st.setup()
    today = date(2026, 12, 1)
    pid = await st.create("u", "Dart", None, None, None, None, ["Variabili", "Funzioni", "Classi"])
    await st.add_cards("u", pid, [("Cos'è final?", "Assegnata una volta"), ("var?", "Tipo dedotto")], today)
    # la tappa in corso eliminata: le successive scalano e la prossima diventa in corso
    assert await st.delete_topic("u", pid, 1)
    topics = (await st.paths("u"))[0]["topics"]
    assert [(t["idx"], t["title"], t["status"]) for t in topics] == [(1, "Funzioni", "doing"), (2, "Classi", "todo")]
    assert not await st.delete_topic("altro", pid, 1)
    data = await st.app_data("u", today)
    card = data["paths"][0]["card_list"][0]
    assert not await st.delete_card("altro", card["id"])
    assert await st.delete_card("u", card["id"])
    assert len((await st.app_data("u", today))["paths"][0]["card_list"]) == 1
    assert not await st.delete_path("altro", pid)
    assert await st.delete_path("u", pid)
    assert await st.paths("u", active_only=False) == []
    cur = await db.execute("SELECT count(*) FROM study_cards")
    assert (await cur.fetchone())[0] == 0
    await db.close()


async def test_devops_container_fermati_apposta(tmp_path, monkeypatch):
    """"Non controllare più X": niente problemi, allarmi o briefing per X; l'elenco sopravvive al riavvio."""
    from alfred_agents import devops as dv
    monkeypatch.setenv("DEVOPS_IGNORE_FILE", str(tmp_path / "ign.json"))
    monkeypatch.setenv("DEVOPS_ADMINS", "fam/marco")
    cs = [{"id": "1", "name": "practiko", "image": "x", "state": "exited", "status": "Exited (137) 2 hours ago",
           "health": None},
          {"id": "2", "name": "alfred_backend", "image": "y", "state": "running", "status": "Up", "health": "unhealthy"}]

    class FakeDocker:
        enabled = True

        async def containers(self):
            return cs

        async def find(self, name):
            return next((c for c in cs if name in c["name"]), None)

    monkeypatch.setattr(dv, "host_resources", lambda: {})
    d = dv.DevOps(docker=FakeDocker(), github=dv.GitHub(token=None, repos=[]))
    assert len(await d.problems()) == 2
    dv.configure(d)
    from alfred_agents.tools import Turn, current_turn
    tok = current_turn.set(Turn(user_id="fam_marco"))
    try:
        out = await dv.container_watch.ainvoke({"container": "practi", "watch": False})
        assert "non controllo più practiko" in out
        assert "Nessun container" in await dv.container_watch.ainvoke({"container": "boh", "watch": False})
    finally:
        current_turn.reset(tok)
    probs = await d.problems()
    assert probs == ["alfred_backend risulta non in salute"]
    assert dv.DevOps(docker=FakeDocker(), github=dv.GitHub(token=None, repos=[])).ignored == {"practiko"}   # salvato
    d.set_ignored("practiko", False)
    assert len(await d.problems()) == 2


def test_etichette_tolte_dalle_risposte():
    from alfred_agents.brain import clean_reply, render_history
    from langchain_core.messages import AIMessage, HumanMessage
    assert clean_reply("[ROUTER][TUTOR] Ecco il piano") == "Ecco il piano"
    assert clean_reply("Ok.\n[Nutrizionista] Mangia la frutta") == "Ok.\nMangia la frutta"
    assert clean_reply("Vedi [qui](https://x.it) e la nota [1]") == "Vedi [qui](https://x.it) e la nota [1]"
    h = render_history([HumanMessage(content="ciao"), AIMessage(content="Ciao!", name="istruzione")], {}, 10)
    assert h[1].content == "Ciao!"                          # niente "[Tutor] " da imitare
