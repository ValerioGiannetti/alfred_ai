"""Clienti potenziali (leads.py): ricerca su Google Places (finta), analisi dei siti, punteggio, archivio,
«non contattare», email solo con base lecita, risposte, richiami, messaggi dell'app."""
from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from alfred_agents import leads as L
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn

UID = "fam_valerio"

OLD_SITE = """<html><head><title>Trattoria</title></head><body>
<a href="/contatti.html">Contatti</a> Scrivici: <a href="mailto:mario.rossi@trattoriadamario.it">Mario</a>
oppure info@trattoriadamario.it — logo.png@2x.png © 2015 Trattoria da Mario</body></html>"""
NEW_SITE = """<html><head><meta name="viewport" content="width=device-width"></head><body>
<a href="https://www.thefork.it/x">Prenota</a> <a href="/contact">Contact</a> © 2019-2026 Pizzeria Bella</body></html>"""


def places_payload():
    return {"places": [
        {"id": "p1", "displayName": {"text": "Trattoria da Mario"}, "formattedAddress": "Via Roma 1, Roma",
         "nationalPhoneNumber": "06 1234567", "websiteUri": "http://www.trattoriadamario.it/", "rating": 4.6,
         "userRatingCount": 820, "primaryTypeDisplayName": {"text": "Ristorante"}, "businessStatus": "OPERATIONAL"},
        {"id": "p2", "displayName": {"text": "Pizzeria Bella"}, "formattedAddress": "Via Po 2, Roma",
         "websiteUri": "https://pizzeriabella.it", "rating": 4.2, "userRatingCount": 90,
         "businessStatus": "OPERATIONAL"},
        {"id": "p3", "displayName": {"text": "Osteria Senza Sito"}, "formattedAddress": "Via Tevere 3, Roma",
         "nationalPhoneNumber": "06 7654321", "rating": 3.5, "userRatingCount": 40, "businessStatus": "OPERATIONAL"},
        {"id": "p4", "displayName": {"text": "Chiusa"}, "businessStatus": "CLOSED_PERMANENTLY"},
    ]}


def transport(seen):
    def handler(req: httpx.Request):
        seen.append(req)
        if req.url.host == "places.googleapis.com":
            return httpx.Response(200, json=places_payload())
        if "trattoriadamario" in req.url.host:
            return httpx.Response(200, text=OLD_SITE)
        if "pizzeriabella" in req.url.host:
            return httpx.Response(200, text=NEW_SITE)
        return httpx.Response(404)
    return httpx.MockTransport(handler)


@pytest.fixture
async def env(tmp_path, monkeypatch):
    s = await Store(str(tmp_path / "a.db")).open()
    clock = SimpleNamespace(t=1_766_000_000.0)
    store = L.LeadStore(s.db, clock=lambda: clock.t)
    await store.setup()
    seen = []
    http = httpx.AsyncClient(transport=transport(seen))
    monkeypatch.setattr("alfred_agents.mail_habits.public_https", lambda url: True)
    leads = L.Leads(store, L.PlacesSearch(http, key="k"), http)
    sent, changes = [], []

    async def notify(uid, title, text, sug=None):
        sent.append((uid, title, text, sug))

    async def changed(uid):
        changes.append(uid)
    leads.notify, leads.on_change = notify, changed
    L.configure(leads)
    tok = current_turn.set(Turn(user_id=UID, tz="Europe/Rome", user_text="x"))
    yield SimpleNamespace(store=store, leads=leads, sent=sent, changes=changes, seen=seen, clock=clock)
    current_turn.reset(tok)
    L.configure(None)
    await http.aclose()
    await s.close()


def test_segnali_e_email():
    sig = L.site_signals(OLD_SITE, "http://www.trattoriadamario.it/", "http://www.trattoriadamario.it/", 400, 2026)
    assert sig["outdated"] and sig["year"] == 2015 and not sig["https"] and not sig["mobile"] and not sig["booking"]
    assert sig["email"] == "info@trattoriadamario.it"                    # il generico dello stesso dominio
    assert sig["contact_url"] == "http://www.trattoriadamario.it/contatti.html"
    sig2 = L.site_signals(NEW_SITE, "https://pizzeriabella.it", "https://pizzeriabella.it/", 300, 2026)
    assert sig2["year"] == 2026 and not sig2["outdated"] and sig2["mobile"] and sig2["booking"] and sig2["https"]
    assert L.pick_email(["a@gmail.com", "info@x.it", "mario@x.it"], "https://www.x.it") == "info@x.it"
    assert L.domain("https://www.Example.it/a") == "example.it" and L.domain("Mario@Example.it") == "example.it"


def test_punteggio_dipende_dall_offerta():
    place = {"reviews": 820, "rating": 4.6}
    old = L.site_signals(OLD_SITE, "u", "http://u", 400, 2026)
    s_site, r_site = L.score(place, old, "sito")
    s_book, r_book = L.score(place, old, "prenotazioni")
    assert s_site == 50 and r_site[0] == "sito fermo al 2015"
    assert r_book[0] == "niente prenotazione online" and "molto frequentato (820 recensioni)" in r_book
    s_none, r_none = L.score({"reviews": 5}, {"reachable": False, "none": True}, "sito")
    assert r_none[0] == "non ha un sito" and s_none >= 45
    assert L.score({}, L.site_signals(NEW_SITE, "u", "https://u", 300, 2026), "prenotazioni")[0] == 0


async def test_trova_salva_ordina_e_niente_doppioni(env):
    out = await L.trova_lead.ainvoke({"cosa": "ristoranti", "dove": "Roma", "offerta": "prenotazioni"})
    assert "3 nuove" in out and "Chiusa" not in out
    assert "☎ 06 1234567" in out and "trattoriadamario.it" in out and "☎ non su Google" in out   # Pizzeria Bella
    body = json.loads(env.seen[0].content)
    assert body["textQuery"] == "ristoranti Roma" and env.seen[0].headers["X-Goog-Api-Key"] == "k"
    ls = await env.store.list(UID)
    assert [x["name"] for x in ls][0] == "Trattoria da Mario"            # punteggio più alto
    assert ls[0]["email"] == "info@trattoriadamario.it" and ls[0]["phone"] == "06 1234567"
    assert env.changes == [UID]
    again = await L.trova_lead.ainvoke({"cosa": "ristoranti", "dove": "Roma", "offerta": "prenotazioni"})
    assert "0 nuove" in again and "3 già presenti" in again


async def test_non_contattare_resta(env):
    await L.trova_lead.ainvoke({"cosa": "ristoranti", "dove": "Roma", "offerta": "sito"})
    mario = next(x for x in await env.store.list(UID) if x["name"] == "Trattoria da Mario")
    assert "non verrà più" in await L.lead_non_contattare.ainvoke({"numero": mario["id"], "motivo": "no grazie"})
    await env.store.delete(UID, mario["id"])
    await L.trova_lead.ainvoke({"cosa": "ristoranti", "dove": "Roma", "offerta": "sito"})
    assert all(x["name"] != "Trattoria da Mario" for x in await env.store.list(UID))   # non torna
    assert await env.store.blocked(UID, "dom:trattoriadamario.it", "mail:info@trattoriadamario.it")


async def test_email_solo_con_base_lecita(env, monkeypatch):
    from alfred_agents import assistant_tools as at
    await L.trova_lead.ainvoke({"cosa": "ristoranti", "dove": "Roma", "offerta": "sito"})
    mario = next(x for x in await env.store.list(UID) if x["name"] == "Trattoria da Mario")
    osteria = next(x for x in await env.store.list(UID) if x["name"] == "Osteria Senza Sito")
    out = await L.lead_proponi_email.ainvoke({"numero": mario["id"], "oggetto": "Sito", "testo": "Buongiorno",
                                              "motivo": "a_freddo"})
    assert "art. 130" in out and "06 1234567" in out and "contatti.html" in out
    out = await L.lead_proponi_email.ainvoke({"numero": osteria["id"], "oggetto": "x", "testo": "y",
                                              "motivo": "ha_chiesto_informazioni"})
    assert "Non ho un'email" in out
    drafts, proposed = [], {}

    class Gmail:
        async def create_draft(self, uid, to, subject, body, **kw):
            drafts.append((to, subject, body))
            return {"id": "d1"}

        async def send_draft(self, uid, did):
            drafts.append(("sent", did))

    async def ready(need="calendar"):
        return None

    async def propose(kind, title, summary, execute, details, **kw):
        proposed.update(kind=kind, title=title, execute=execute, details=details)
        return "card"
    monkeypatch.setattr(at, "_google", SimpleNamespace(gmail=Gmail()))
    monkeypatch.setattr(at, "_ready", ready)
    monkeypatch.setattr(at, "_propose", propose)
    out = await L.lead_proponi_email.ainvoke({"numero": mario["id"], "oggetto": "Preventivo sito",
                                              "testo": "Buongiorno, come da sua richiesta…\nValerio",
                                              "motivo": "ha_chiesto_informazioni"})
    assert out == "card" and proposed["kind"] == "lead.email"
    assert "non la ricontatterò" in drafts[0][2]                          # modo semplice per dire di no
    assert any("ti ha chiesto informazioni" in d for d in proposed["details"])
    res = await proposed["execute"]()
    assert res["status"] == "done" and drafts[-1] == ("sent", "d1")
    m = await env.store.get(UID, mario["id"])
    assert m["status"] == "contattato" and m["channel"] == "email" and m["contacted_at"]
    from alfred_agents.autonomy import KINDS
    assert "lead.email" not in KINDS                                      # mai autorizzabile in modo permanente


async def test_risposte_e_richiami(env):
    await L.trova_lead.ainvoke({"cosa": "ristoranti", "dove": "Roma", "offerta": "sito"})
    ls = {x["name"]: x for x in await env.store.list(UID)}
    mario, bella = ls["Trattoria da Mario"], ls["Pizzeria Bella"]
    await L.lead_aggiorna.ainvoke({"numero": mario["id"], "stato": "contattato", "canale": "telefono",
                                   "nota": "vuole un preventivo"})
    await L.lead_aggiorna.ainvoke({"numero": bella["id"], "stato": "contattato", "canale": "linkedin"})
    # risponde qualcuno con gmail: non basta il dominio
    assert await env.leads.on_email(UID, {"from": "pinco@gmail.com", "subject": "x"}) == []
    hit = await env.leads.on_email(UID, {"from": "mario.rossi@trattoriadamario.it", "subject": "Re: preventivo"})
    assert hit == [mario["id"]]
    assert (await env.store.get(UID, mario["id"]))["status"] == "risposto"
    assert "ti ha risposto" in env.sent[-1][1] and env.sent[-1][3]["acceptLabel"] == "Leggi e rispondi"
    env.clock.t += 8 * 86400
    await env.leads.tick()
    assert any("Richiamo: Pizzeria Bella" in s[1] for s in env.sent)
    n = len(env.sent)
    await env.leads.tick()
    assert len(env.sent) == n                                              # un solo richiamo
    await L.lead_aggiorna.ainvoke({"numero": bella["id"], "richiama_tra_giorni": 2})
    env.clock.t += 3 * 86400
    await env.leads.tick()
    assert "⏰" in env.sent[-1][1]


async def test_pulizia_dei_mai_contattati(env):
    await L.trova_lead.ainvoke({"cosa": "ristoranti", "dove": "Roma", "offerta": "sito"})
    ls = await env.store.list(UID)
    await env.store.update(UID, ls[0]["id"], "contattato", channel="telefono")
    env.clock.t += 31 * 86400
    assert await env.store.cleanup() == 2
    assert [x["id"] for x in await env.store.list(UID)] == [ls[0]["id"]]


async def test_scheda_elenco_e_app(env):
    from alfred_agents.service import AlfredService
    await L.trova_lead.ainvoke({"cosa": "ristoranti", "dove": "Roma", "offerta": "sito"})
    mario = next(x for x in await env.store.list(UID) if x["name"] == "Trattoria da Mario")
    scheda = await L.lead_scheda.ainvoke({"numero": mario["id"]})
    assert "06 1234567" in scheda and "non email" in scheda
    elenco = await L.lead_elenco.ainvoke({})
    assert "Trattoria" in elenco and "☎ 06 1234567" in elenco
    out, sent = [], []

    async def send(e):
        out.append(e)

    async def broadcast(uid, e):
        sent.append(e)
    svc = SimpleNamespace(leads=env.leads, hub=SimpleNamespace(broadcast=broadcast))
    svc.push_leads = lambda uid: AlfredService.push_leads(svc, uid)
    conn = SimpleNamespace(user=SimpleNamespace(id=UID), send=send)
    await AlfredService.on_leads(svc, conn, {"type": "leads.request", "payload": {}})
    assert out[-1]["type"] == "leads.list" and len(out[-1]["payload"]["leads"]) == 3
    await AlfredService.on_leads(svc, conn, {"type": "leads.update",
                                             "payload": {"id": mario["id"], "op": "status", "status": "cliente"}})
    assert next(x for x in sent[-1]["payload"]["leads"] if x["id"] == mario["id"])["status"] == "cliente"
    await AlfredService.on_leads(svc, conn, {"type": "leads.update", "payload": {"id": mario["id"], "op": "boh"}})
    assert out[-1]["payload"]["code"] == "bad_request"
    await AlfredService.on_leads(svc, conn, {"type": "leads.update", "payload": {"id": mario["id"], "op": "delete"}})
    assert len(sent[-1]["payload"]["leads"]) == 2


def test_routing_e_tool():
    from pathlib import Path

    from alfred_agents.routing_cues import CUES
    from alfred_agents.skills import SkillRegistry
    from alfred_agents.tools import build_tools
    for s in ("trovami clienti per il mio sito", "prepara il richiamo per il lead n° 4", "cerco clienti potenziali"):
        assert CUES["business"].search(s), s
    reg = SkillRegistry(Path(__file__).resolve().parents[1] / "skills")
    names = {t.name for t in build_tools(reg, None)["business"]}
    assert {"trova_lead", "lead_proponi_email", "lead_non_contattare"} <= names
