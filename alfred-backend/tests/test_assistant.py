"""Agenda, Comunicazioni, Briefing: OAuth Google (PKCE, token cifrati), conferme, scheduler, push FCM.
Tutto senza rete: Google, Gmail, Open-Meteo e FCM sono simulati."""
from __future__ import annotations

import asyncio
import base64
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import aiosqlite
import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

import rest_new
from alfred_agents.actions import ActionManager, ConsentError
from alfred_agents.auth import Authenticator, token_hash
from alfred_agents.brain import Assignment, ExpertResult, Route
from alfred_agents.briefing import BriefingBuilder, BriefingScheduler, briefing_text
from alfred_agents.config import Settings
from alfred_agents.fcm import FcmSender
from alfred_agents.graph import build_graph
from alfred_agents.memory import NullMemory
from alfred_agents.service import AlfredService
from alfred_agents.skills import SkillRegistry
from alfred_agents.store import Store
from alfred_agents.tools import build_tools
from alfred_agents import assistant_tools as at
from alfred_google import GoogleAuth, GoogleConfig, GoogleNotConnected, GoogleService
from alfred_google.gmail import build_raw, extract_body
from alfred_google.oauth import CALENDAR_SCOPE, GMAIL_SCOPE

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "token-assistente"
USER = "fam/valerio"
UID = "fam_valerio"


def b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


# --------------------------------------------------------------------------- consenso
async def test_action_manager():
    clock = [1000.0]
    m = ActionManager(ttl_s=60, clock=lambda: clock[0])
    calls = []

    async def run():
        calls.append(1)
        return {"status": "done", "message": "ok"}
    a = m.propose("u1", "calendar.create", "t", "s", run)
    with pytest.raises(ConsentError):
        await m.confirm(a.id, "u2", True)          # altro utente
    with pytest.raises(ConsentError):
        await m.confirm(a.id, "u1", False)         # niente consenso
    _, res = await m.confirm(a.id, "u1", True)
    assert res["status"] == "done" and calls == [1]
    with pytest.raises(ConsentError):
        await m.confirm(a.id, "u1", True)          # una sola volta
    b = m.propose("u1", "email.send", "t", "s", run)
    clock[0] += 61
    with pytest.raises(ConsentError, match="scaduta"):
        await m.confirm(b.id, "u1", True)
    assert calls == [1]


# --------------------------------------------------------------------------- OAuth Google
class GoogleMock:
    """Simula token endpoint, userinfo, revoke, Calendar e Gmail."""

    def __init__(self):
        self.events: dict[str, dict] = {}
        self.drafts: dict[str, dict] = {}
        self.sent: list[dict] = []
        self.refreshes = 0
        self.revoked: list[str] = []
        self.revoke_refresh = False
        self.last_exchange: dict = {}

    def __call__(self, req: httpx.Request) -> httpx.Response:
        url, m = str(req.url), req.method
        if url.startswith("https://oauth2.googleapis.com/token"):
            form = parse_qs(req.content.decode())
            if form["grant_type"][0] == "authorization_code":
                self.last_exchange = form
                return httpx.Response(200, json={"access_token": "at1", "expires_in": 3600, "refresh_token": "rt-secret",
                                                 "scope": f"openid email {CALENDAR_SCOPE} {GMAIL_SCOPE}"})
            if self.revoke_refresh:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.refreshes += 1
            assert form["refresh_token"] == ["rt-secret"]
            return httpx.Response(200, json={"access_token": f"at-r{self.refreshes}", "expires_in": 3600})
        if url.startswith("https://openidconnect.googleapis.com/v1/userinfo"):
            return httpx.Response(200, json={"email": "valerio@example.com"})
        if url.startswith("https://oauth2.googleapis.com/revoke"):
            self.revoked.append(req.content.decode())
            return httpx.Response(200)
        if "calendar/v3/calendars/primary/events" in url:
            assert req.headers["authorization"].startswith("Bearer at")
            path = req.url.path.rsplit("/events", 1)[1].strip("/")
            if m == "GET" and not path:
                return httpx.Response(200, json={"items": list(self.events.values())})
            if m == "GET":
                return httpx.Response(200, json=self.events[path])
            if m == "POST":
                ev = {**json.loads(req.content), "id": f"ev{len(self.events) + 1}", "htmlLink": "https://cal/x"}
                self.events[ev["id"]] = ev
                return httpx.Response(200, json=ev)
            if m == "PATCH":
                self.events[path].update(json.loads(req.content))
                return httpx.Response(200, json=self.events[path])
            if m == "DELETE":
                self.events.pop(path)
                return httpx.Response(204)
        if "gmail/v1/users/me" in url:
            p = req.url.path
            if p.endswith("/messages") and m == "GET":
                return httpx.Response(200, json={"messages": [{"id": "m1"}]})
            if p.endswith("/messages/m1"):
                return httpx.Response(200, json={
                    "id": "m1", "threadId": "t1", "labelIds": ["UNREAD", "IMPORTANT"], "snippet": "Ci vediamo?",
                    "payload": {"headers": [{"name": "From", "value": "Luca Bianchi <luca@example.com>"},
                                            {"name": "Subject", "value": "Riunione"},
                                            {"name": "Date", "value": "Mon, 30 Nov 2026 09:00:00 +0100"},
                                            {"name": "Message-ID", "value": "<abc@mail>"}],
                                "mimeType": "text/plain", "body": {"data": b64("Ciao, giovedì alle 15 va bene?")}}})
            if p.endswith("/drafts") and m == "POST":
                d = {"id": f"d{len(self.drafts) + 1}", **json.loads(req.content)}
                self.drafts[d["id"]] = d
                return httpx.Response(200, json=d)
            if p.endswith("/drafts/send"):
                self.sent.append(self.drafts[json.loads(req.content)["id"]])
                return httpx.Response(200, json={"id": "sent1"})
        return httpx.Response(404, text=f"non simulato: {m} {url}")


def google_cfg() -> GoogleConfig:
    return GoogleConfig(client_id="cid", client_secret="csecret", public_base_url="https://alfred.example.com",
                        secret_key=Fernet.generate_key().decode())


async def test_oauth_pkce_token_cifrato_refresh_e_revoca(tmp_path):
    mock = GoogleMock()
    db = await aiosqlite.connect(tmp_path / "g.db")
    auth = GoogleAuth(google_cfg(), db, httpx.AsyncClient(transport=httpx.MockTransport(mock)))
    await auth.setup()
    url = auth.start("u1")
    q = parse_qs(urlparse(url).query)
    assert q["redirect_uri"] == ["https://alfred.example.com/oauth/google/callback"]
    assert q["code_challenge_method"] == ["S256"] and q["access_type"] == ["offline"]
    assert CALENDAR_SCOPE in q["scope"][0] and GMAIL_SCOPE in q["scope"][0]
    user, email, missing = await auth.finish(q["state"][0], "code123")
    assert (user, email, missing) == ("u1", "valerio@example.com", [])
    assert "code_verifier" in mock.last_exchange
    with pytest.raises(GoogleNotConnected):
        await auth.finish(q["state"][0], "code123")  # state monouso
    row = await (await db.execute("SELECT refresh_enc FROM google_tokens")).fetchone()
    assert "rt-secret" not in row[0]  # cifrato a riposo
    assert (await auth.status("u1"))["gmail"] is True

    auth._access.clear()
    assert await auth.access_token("u1") == "at-r1" and mock.refreshes == 1
    mock.revoke_refresh = True
    auth._access.clear()
    with pytest.raises(GoogleNotConnected, match="ricollega"):
        await auth.access_token("u1")
    assert (await auth.status("u1"))["connected"] is False  # token invalido cancellato
    await db.close()


def test_gmail_utility():
    payload = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/html", "body": {"data": b64("<p>Ciao <b>Valerio</b></p><script>x()</script>")}},
        {"mimeType": "application/pdf", "filename": "f.pdf", "body": {"attachmentId": "a"}}]}
    assert extract_body(payload) == "Ciao Valerio"
    raw = base64.urlsafe_b64decode(build_raw("a@b.it", "Re: X", "testo", in_reply_to="<m@x>"))
    assert b"In-Reply-To: <m@x>" in raw and b"To: a@b.it" in raw


async def test_fcm_firma_jwt():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    seen = []

    def handler(req):
        seen.append(req)
        if "token" in str(req.url):
            jwt = parse_qs(req.content.decode())["assertion"][0]
            head, claims, sig = jwt.split(".")
            pad = lambda s: s + "=" * (-len(s) % 4)
            c = json.loads(base64.urlsafe_b64decode(pad(claims)))
            assert c["scope"].endswith("firebase.messaging") and c["iss"] == "sa@p.iam"
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.asymmetric import padding
            key.public_key().verify(base64.urlsafe_b64decode(pad(sig)), f"{head}.{claims}".encode(),
                                    padding.PKCS1v15(), hashes.SHA256())
            return httpx.Response(200, json={"access_token": "fcm-at", "expires_in": 3600})
        body = json.loads(req.content)
        if body["message"]["token"] == "morto":
            return httpx.Response(404, text='{"error":{"status":"NOT_FOUND","details":[{"errorCode":"UNREGISTERED"}]}}')
        assert body["message"]["data"] == {"type": "chat", "title": "Buongiorno", "body": "x"}
        return httpx.Response(200, json={"name": "ok"})

    f = FcmSender({"project_id": "p", "client_email": "sa@p.iam", "private_key": pem,
                   "token_uri": "https://oauth2.googleapis.com/token"},
                  httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert await f.send("tok", {"type": "chat", "title": "Buongiorno", "body": "x"}) == "ok"
    assert await f.send("morto", {"type": "chat", "title": "Buongiorno", "body": "x"}) == "unregistered"
    assert sum("token" in str(r.url) for r in seen) == 1  # token di accesso riusato


# --------------------------------------------------------------------------- end-to-end via WebSocket
class AssistantBrain:
    """Router e agent finti che chiamano i VERI tool (come farebbe il modello)."""

    def __init__(self):
        self.composed = []

    async def route(self, history, ctx):
        t = next(str(m.content) for m in reversed(history) if isinstance(m, HumanMessage)).lower()
        for word, expert in (("dentista", "agenda"), ("sposta", "agenda"), ("libero", "agenda"),
                             ("rispondi", "comunicazioni"), ("email", "comunicazioni"), ("giornata", "briefing")):
            if word in t:
                return Route(assignments=[Assignment(expert=expert, task=t)])
        return Route()

    async def run_expert(self, name, task, history, ctx):
        t = task
        tomorrow = (datetime.now(ZoneInfo("Europe/Rome")) + timedelta(days=1)).date().isoformat()
        if name == "agenda" and "dentista" in t and "sposta" not in t:
            out = await at.propose_calendar_event.ainvoke({"title": "Dentista", "day": tomorrow, "start_time": "10:00"})
        elif name == "agenda" and "sposta" in t:
            listing = await at.list_calendar_events.ainvoke({"from_date": tomorrow})
            ev_id = listing.split("id=")[1].split(" ")[0]
            out = await at.propose_calendar_change.ainvoke({"event_id": ev_id, "new_start_time": "11:30"})
        elif name == "agenda":
            out = await at.find_free_time.ainvoke({"day": tomorrow, "duration_minutes": 60})
        elif name == "comunicazioni" and "rispondi" in t:
            await at.read_email.ainvoke({"message_id": "m1"})
            out = await at.propose_email.ainvoke({"to": "luca@example.com", "subject": "Riunione",
                                                  "body": "Ciao Luca, giovedì alle 15 va benissimo.\nValerio",
                                                  "reply_to_message_id": "m1"})
        elif name == "comunicazioni":
            out = await at.search_email.ainvoke({"query": "is:unread"})
        else:
            out = await at.get_briefing.ainvoke({"kind": "oggi"})
        return ExpertResult(name, name.capitalize(), out)

    async def chat(self, history, ctx):
        self.chat_ctx = ctx
        return "Ciao!"

    async def learn(self, *a, **k):
        from alfred_agents.brain import Learned
        return Learned()

    async def compose(self, skill, instruction, data):
        self.composed.append((skill, instruction, data))
        return f"☀️ Buongiorno! {data.splitlines()[0]}"

    async def coach(self, *a):
        return ""


class FakeFcm:
    def __init__(self):
        self.sent = []

    async def send(self, token, data, notify=False):
        self.sent.append((token, data))
        return "ok"


class FakeWeather:
    async def daily(self, city, tz, days=2):
        today = datetime.now(ZoneInfo(tz)).date()
        return [{"date": (today + timedelta(days=i)).isoformat(), "city": city, "desc": "sereno", "tmin": 8,
                 "tmax": 16, "rain_prob": 10} for i in range(days)]


@pytest.fixture
def env(tmp_path):
    mock = GoogleMock()
    brain = AssistantBrain()
    fcm = FakeFcm()
    holder = {}

    @asynccontextmanager
    async def services():
        settings = Settings(db_path=str(tmp_path / "a.db"), checkpoint_db=str(tmp_path / "c.db"),
                            skills_dir=ROOT / "skills", users=f"{token_hash(TOKEN)}={USER}", memory_learning=False)
        store = await Store(settings.db_path).open()
        registry = SkillRegistry(settings.skills_dir)
        auth = GoogleAuth(google_cfg(), store.db, httpx.AsyncClient(transport=httpx.MockTransport(mock)))
        await auth.setup()
        google = GoogleService(auth)
        actions = ActionManager()
        briefing = BriefingBuilder(store, google, FakeWeather(), "Roma")
        build_tools(registry, None, None, google=google, actions=actions, briefing=briefing)
        graph = build_graph(brain, registry, checkpointer=InMemorySaver())
        svc = AlfredService(settings, store, NullMemory(), registry, brain, graph, None, None,
                            google=google, actions=actions, briefing=briefing, fcm=fcm)
        holder["svc"] = svc
        yield Authenticator(settings.users), svc
        await store.close()

    with TestClient(rest_new.create_app(services)) as client:
        yield client, mock, brain, fcm, holder


def ws(client):
    return client.websocket_connect("/ws/agent", headers={"Authorization": f"Bearer {TOKEN}"})


def send(w, type_, payload, id_=None):
    w.send_text(json.dumps({"type": type_, "id": id_ or f"m{time.time_ns()}", "ts": 0, "payload": payload}))


def until(w, type_, limit=30):
    frames = []
    for _ in range(limit):
        f = w.receive_json()
        frames.append(f)
        if f["type"] == type_:
            return f, frames
    raise AssertionError(f"{type_} non arrivato: {[x['type'] for x in frames]}")


def connect_google(client, w):
    send(w, "google.connect", {})
    url = until(w, "google.auth_url")[0]["payload"]["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    page = client.get("/oauth/google/callback", params={"state": state, "code": "c"})
    assert page.status_code == 200 and "valerio@example.com" in page.text
    st = until(w, "google.status")[0]["payload"]
    assert st["connected"] and st["email"] == "valerio@example.com"


def test_agenda_con_conferma(env):
    client, mock, *_ = env
    with ws(client) as w:
        first = w.receive_json()
        assert first["type"] == "google.status" and first["payload"]["connected"] is False
        send(w, "chat.message", {"text": "Fissami il dentista domani alle 10"})
        reply, frames = until(w, "chat.reply")
        assert "Google non è collegato" in reply["payload"]["text"]

        connect_google(client, w)
        send(w, "chat.message", {"text": "Fissami il dentista domani alle 10"})
        prop, _ = until(w, "action.proposal")
        p = prop["payload"]
        assert p["kind"] == "calendar.create" and "Dentista" in p["title"] and not mock.events  # niente prima del sì
        send(w, "action.confirm", {"proposalId": p["proposalId"], "consent": True})
        res, _ = until(w, "action.result")
        assert res["payload"]["status"] == "done"
        ev = next(iter(mock.events.values()))
        assert ev["summary"] == "Dentista" and ev["start"]["dateTime"].endswith("10:00:00+01:00")
        assert ev["end"]["timeZone"] == "Europe/Rome"

        mock.events["ev1"]["start"] = {"dateTime": ev["start"]["dateTime"]}
        mock.events["ev1"]["end"] = {"dateTime": ev["end"]["dateTime"]}
        send(w, "chat.message", {"text": "Sposta il dentista"})
        prop, _ = until(w, "action.proposal")
        assert prop["payload"]["kind"] == "calendar.update" and "11:30" in prop["payload"]["summary"]
        send(w, "action.cancel", {"proposalId": prop["payload"]["proposalId"]})
        res, _ = until(w, "action.result")
        assert res["payload"]["status"] == "cancelled"
        assert mock.events["ev1"]["start"]["dateTime"].endswith("10:00:00+01:00")  # annullato: invariato

        send(w, "chat.message", {"text": "Quando sono libero domani?"})
        reply, _ = until(w, "chat.reply")
        assert "Fasce libere" in reply["payload"]["text"] and "08:00–10:00" in reply["payload"]["text"]


def test_email_bozza_poi_invio_con_consenso(env):
    client, mock, *_ = env
    with ws(client) as w:
        w.receive_json()
        connect_google(client, w)
        send(w, "chat.message", {"text": "Rispondi a Luca che giovedì va bene"})
        prop, frames = until(w, "action.proposal")
        p = prop["payload"]
        assert p["kind"] == "email.send" and "luca@example.com" in p["details"][0]
        assert len(mock.drafts) == 1 and not mock.sent           # bozza sì, invio no
        draft = next(iter(mock.drafts.values()))
        raw = base64.urlsafe_b64decode(draft["message"]["raw"] + "==").decode()
        assert "In-Reply-To: <abc@mail>" in raw and draft["message"]["threadId"] == "t1"
        send(w, "action.confirm", {"proposalId": p["proposalId"], "consent": True})
        res, _ = until(w, "action.result")
        assert res["payload"]["status"] == "done" and len(mock.sent) == 1
        send(w, "action.confirm", {"proposalId": p["proposalId"], "consent": True})  # doppio tocco
        res, _ = until(w, "action.result")
        assert res["payload"]["status"] == "failed" and len(mock.sent) == 1


def test_briefing_a_richiesta_e_programmato(env):
    client, mock, brain, fcm, holder = env
    svc = holder["svc"]
    with ws(client) as w:
        w.receive_json()
        connect_google(client, w)
        send(w, "device.register", {"fcmToken": "tok1", "timezone": "Europe/Rome"})
        send(w, "briefing.config", {"morning": {"enabled": True, "time": "07:30"},
                                    "evening": {"enabled": False, "time": "21:00"}})
        send(w, "chat.message", {"text": "Com'è la giornata?"})
        reply, _ = until(w, "chat.reply")
        text = reply["payload"]["text"]
        assert "Meteo di oggi a Roma: sereno" in text and "Posta non letta" in text and "Riunione" in text

        # scheduler: alle 07:40 ora di Roma il briefing del mattino parte una volta sola
        when = datetime(2026, 12, 1, 7, 40, tzinfo=ZoneInfo("Europe/Rome")).astimezone(ZoneInfo("UTC"))
        sched = BriefingScheduler(svc)
        sent = client.portal.call(sched.tick, when)
        assert sent == [(UID, "mattino")]
        assert client.portal.call(sched.tick, when + timedelta(minutes=5)) == []        # niente doppioni
        late = datetime(2026, 12, 2, 11, 0, tzinfo=ZoneInfo("Europe/Rome")).astimezone(ZoneInfo("UTC"))
        assert client.portal.call(sched.tick, late) == []                                # troppo tardi: saltato
        f, _ = until(w, "chat.reply")
        assert f["payload"]["agent"] == "Briefing" and f["payload"]["text"].startswith("☀️ Buongiorno")
    assert brain.composed[0][0] == "briefing" and "MATTINO" in brain.composed[0][1]
    assert fcm.sent and fcm.sent[0][0] == "tok1" and fcm.sent[0][1]["type"] == "chat"
    state = client.portal.call(svc.graph.aget_state, {"configurable": {"thread_id": UID}})
    assert any(getattr(m, "name", None) == "briefing" for m in state.values["messages"])  # rispondibile in chat


async def test_briefing_text_senza_google(tmp_path):
    store = await Store(str(tmp_path / "s.db")).open()
    await store.update_profile("u", {"name": "Valerio"})
    data = await BriefingBuilder(store, None, FakeWeather()).build("u", "sera", "Europe/Rome")
    text = briefing_text(data)
    assert "«signore»" in text and "Meteo di domani a Roma" in text and "Agenda di domani: non configurato" in text
    await store.close()


async def test_meteo_del_briefing_dalla_posizione_del_telefono(tmp_path):
    from alfred_agents.briefing import BriefingBuilder
    from alfred_agents.store import Store
    import time as _t

    class W:
        def __init__(self): self.calls = []
        async def daily(self, city, tz, days=2, coords=None):
            from datetime import date
            self.calls.append((city, coords))
            return [{"date": date.today().isoformat(), "city": city, "desc": "sereno", "tmin": 5, "tmax": 14,
                     "rain_prob": 0}]

    store = await Store(str(tmp_path / "w.db")).open()
    await store.update_profile("fam_v", {"city": "Montepulciano"})
    w = W()
    b = BriefingBuilder(store, None, w, "Roma")
    await b.build("fam_v", "oggi", "Europe/Rome")
    assert w.calls[-1] == ("Montepulciano", None)          # nessuna posizione: città del profilo
    await store.update_settings("fam_v", {"location": {"lat": 42.003, "lng": 12.62, "city": "Fonte Nuova",
                                                       "ts": int(_t.time() * 1000)}})
    await b.build("fam_v", "oggi", "Europe/Rome")
    assert w.calls[-1] == ("Fonte Nuova", (42.003, 12.62))  # posizione del telefono
    await store.close()


async def test_elimina_programma_con_conferma(tmp_path):
    from alfred_agents import assistant_tools as at
    from alfred_agents.actions import ActionManager
    from alfred_agents.tools import Turn, current_turn, set_plan_deleter, _delete_tool
    deleted = []

    async def deleter(user, domain):
        deleted.append((user, domain))
        return True

    actions = ActionManager()
    at.configure(google=None, actions=actions, briefing=None)
    set_plan_deleter(deleter)
    turn = Turn(user_id="fam_v", profile={}, user_text="Elimina il piano di allenamento")
    tok = current_turn.set(turn)
    try:
        out = await _delete_tool("training", "di allenamento").ainvoke({})
        assert "conferma" in out and not deleted              # niente senza il tocco dell'utente
        prop = turn.proposals[0]["payload"]
        assert prop["kind"] == "plan.delete"
        act, res = await actions.confirm(prop["proposalId"], "fam_v", True)
        assert deleted == [("fam_v", "training")] and res["status"] == "done"
    finally:
        current_turn.reset(tok)


def test_briefing_della_sera_dice_quale_giorno_e_quale():
    """Giovedì sera: tutto ciò che è elencato è di venerdì, e va scritto. Prima c'era solo
    "giorno di riferimento: Venerdì" e il modello diceva "domani è sabato" e dava il ripasso per già finito."""
    from alfred_agents.briefing import briefing_text
    text = briefing_text({
        "kind": "sera", "now": "2026-12-03 21:39", "tz": "Europe/Rome", "target_day": "Venerdì 2026-12-04",
        "target": "2026-12-04",
        "events": [{"start": "2026-12-04T21:00", "end": "2026-12-04T21:30", "title": "Ripasso schede Flutter"}],
        "study": {"due": {"Flutter": 6}, "doing": []},
        "progress": {"checks": {}, "meals_logged": 2, "meals_kcal": 1450, "workouts": 0, "workout_kcal": 0},
    })
    assert "ADESSO è Giovedì 3 dicembre 2026, ore 21:39" in text
    assert "DOMANI è Venerdì 4 dicembre 2026" in text
    assert "niente di quell'elenco è già successo" in text
    assert "Agenda di domani (Venerdì 4 dicembre 2026):" in text and "21:00–21:30 Ripasso schede Flutter" in text
    assert "Da ripassare domani: 6 schede di Flutter (ricordalo per domani)" in text
    assert "Pasti registrati oggi: 2" in text


def test_briefing_del_mattino_parla_di_oggi():
    from alfred_agents.briefing import briefing_text
    text = briefing_text({"kind": "mattino", "now": "2026-12-04 07:30", "tz": "Europe/Rome",
                          "target_day": "Venerdì 2026-12-04", "target": "2026-12-04", "events": []})
    assert "ADESSO è Venerdì 4 dicembre 2026" in text and "Agenda di oggi: nessun impegno" in text
    assert "sono di DOMANI" not in text


def test_notizie_dal_web():
    from alfred_agents.news import format_news
    out = format_news([
        {"title": "Manovra approvata", "url": "https://www.ansa.it/a", "published_date": "2026-12-04T09:10:00",
         "content": "Il Senato ha approvato…"},
        {"title": "Manovra approvata", "url": "https://www.ansa.it/b", "content": "doppione"},
        {"title": "Link non sicuro", "url": "http://x.it", "content": "?"},
    ])
    assert out.count("Manovra approvata") == 1 and "(ansa.it, 2026-12-04T09:10) https://www.ansa.it/a" in out
    assert "Link non sicuro" not in out and "testo di terzi" in out
    assert "Nessuna notizia" in format_news([])


async def test_notizie_senza_chiave(monkeypatch):
    from alfred_agents.news import news_today
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    out = await news_today.ainvoke({})
    assert "TAVILY_API_KEY" in out and "NON usare agenda" in out


def test_briefing_email_non_sono_impegni():
    from alfred_agents.briefing import briefing_text
    text = briefing_text({"kind": "oggi", "now": "2026-12-04 13:29", "tz": "Europe/Rome",
                          "target_day": "Venerdì 2026-12-04", "target": "2026-12-04", "events": [],
                          "mail": [{"from": "HR Acme", "subject": "Conferma colloquio", "snippet": "ci vediamo lunedì"}]})
    assert "Agenda di oggi: nessun impegno" in text and "Le email NON sono impegni" in text


def test_strumento_notizie_al_briefing():
    from pathlib import Path
    from alfred_agents.skills import SkillRegistry
    from alfred_agents.tools import build_tools
    tools = build_tools(SkillRegistry(Path(__file__).resolve().parent.parent / "skills"))
    assert "news_today" in [t.name for t in tools["briefing"]]


def test_quadro_della_giornata_nel_contesto(env):
    client, mock, brain, *_ = env
    with ws(client) as w:
        w.receive_json()
        connect_google(client, w)
        send(w, "chat.message", {"text": "ciao Alfred"})
        until(w, "chat.reply")
    ctx = brain.chat_ctx
    assert "## Quadro della giornata" in ctx
    assert "Meteo oggi: sereno, 8–16 °C, pioggia 10% (Roma)" in ctx
    assert "Agenda di oggi:" in ctx
    assert "Posta" not in ctx.split("## Quadro della giornata")[1]          # la posta resta fuori dal quadro


def test_vocale_stesso_lavoro_risposta_breve(env):
    """Con la voce il turno è lo stesso (stessi esperti e tool): cambia solo la risposta parlata."""
    client, mock, brain, *_ = env
    with ws(client) as w:
        w.receive_json()
        send(w, "chat.message", {"text": "ciao Alfred", "source": "voice"})
        until(w, "chat.reply")
    ctx = brain.chat_ctx
    assert "Messaggio VOCALE" in ctx and "Breve vale SOLO per la risposta parlata" in ctx
    assert "salvare codice e file dei progetti" in ctx
