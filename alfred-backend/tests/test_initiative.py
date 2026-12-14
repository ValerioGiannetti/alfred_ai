"""Iniziativa di Alfred: nuove situazioni (ora di uscire, treno, compleanni, meteo estremo, email senza risposta),
proposte urgenti, la riflessione del modello due volte al giorno e le iniziative autorizzate fatte da sole."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from alfred_agents import reflection as rf
from alfred_agents.advisor import ADVICE
from alfred_agents.overview import signals
from tests.test_proactive import RAINY, TODAY, UID, FakeBrain, FakeOverview, at, env  # noqa: F401

BASE = {"tz": "Europe/Rome", "weather": {"city": "Roma", "desc": "sereno", "tmin": 5, "tmax": 14, "rain_prob": 0},
        "plans": {}, "events": [], "home": None, "trips": [], "study": None, "money": None, "progress": {}}


def kinds(data, now="09:00"):
    return [s.kind for s in signals({**BASE, **data, "now": f"{TODAY} {now}"})]


# --------------------------------------------------------------------------- situazioni nuove
def test_ora_di_uscire():
    ev = [{"title": "Dentista", "start": f"{TODAY}T10:15", "end": f"{TODAY}T11:00", "location": "Via Roma 1"}]
    assert "leave" in kinds({"events": ev}, "09:00")                          # tra 75 minuti
    assert "leave" not in kinds({"events": ev}, "08:00")                      # troppo presto
    assert "leave" not in kinds({"events": ev}, "09:50")                      # troppo tardi per avvisare
    assert "leave" not in kinds({"events": [{**ev[0], "location": ""}]})      # senza luogo: niente


def test_treno_in_ritardo_o_soppresso():
    trip = {"destination": "Milano", "days_left": 0, "todo": 0,
            "train_status": ["FR 9612 Roma→Milano: ritardo 25 min, non ancora partito."]}
    assert "train" in kinds({"trips": [trip]})
    trip["train_status"] = ["FR 9612 Roma→Milano: ritardo 5 min, non ancora partito."]
    assert "train" not in kinds({"trips": [trip]})
    trip["train_status"] = ["Treno 9612 Roma→Milano: SOPPRESSO (cancellato o con variazioni)."]
    assert "train" in kinds({"trips": [trip]})


def test_compleanno_e_meteo_estremo():
    assert "birthday" in kinds({"events_tomorrow": [{"title": "Compleanno di Giulia", "all_day": True}]})
    assert "weather-alert" in kinds({"weather_tomorrow": {"desc": "temporale forte", "tmin": 10, "tmax": 18}})
    assert "weather-alert" in kinds({"weather_tomorrow": {"desc": "sereno", "tmin": 22, "tmax": 37}})
    assert "weather-alert" not in kinds({"weather_tomorrow": {"desc": "nuvoloso", "tmin": 4, "tmax": 12}})


def test_cosa_si_puo_fare_da_solo():
    # solo i consigli che toccano i programmi dell'utente; mai email, prenotazioni, pagamenti
    assert {k for k, a in ADVICE.items() if a.act} == {"rain-training", "clash-training", "busy-training",
                                                        "sleep-training"}


# --------------------------------------------------------------------------- proposte urgenti
async def test_ora_di_uscire_anche_alle_8_e_senza_pausa_di_3_ore(env):
    svc, eng, _ = env
    ev = [{"title": "Visita", "start": f"{TODAY}T09:15", "end": f"{TODAY}T10:00", "location": "Ospedale"}]
    svc.overview = FakeOverview({**BASE, "events": ev})
    svc.brain = FakeBrain("Alle 9:15 ha la visita all'Ospedale: controllo quanto ci vuole?")
    sent = await eng.tick(at(TODAY, 8, 0))                                    # prima delle 8:30: urgente sì
    assert sent == [(UID, f"advisor:{TODAY}:leave-Visita")]
    assert svc.hub.sent[0][1]["payload"]["suggestion"]["rule"] == "advisor:leave"


# --------------------------------------------------------------------------- fatto da solo, se autorizzato
class FakeAutonomy:
    def __init__(self, allowed: bool):
        self.allowed, self.records = allowed, []

    async def check(self, uid, kind, facts, from_trigger=False):
        return type("R", (), {"id": 7})() if self.allowed and kind == "proactive.act" else None

    async def record(self, uid, kind, title, summary, source, result, rule_id=None):
        self.records.append((kind, title, result["status"], rule_id))
        return 1


async def test_iniziativa_autorizzata_lo_fa_e_lo_dice(env):
    svc, eng, _ = env
    svc.overview = FakeOverview(RAINY)
    svc.brain = FakeBrain("Piove, ti preparo il chiuso?")
    svc.autonomy = FakeAutonomy(True)
    runs = []

    async def run_initiative(uid, title, instruction):
        runs.append((uid, title, instruction))
        return {"reply": "Ho messo un circuito in casa da 40 minuti al posto della corsa."}
    svc.run_initiative = run_initiative
    sent = await eng.tick(at(TODAY, 9))
    assert sent == [(UID, f"advisor:{TODAY}:rain-training")]
    assert runs and "metti nella scheda di oggi" in runs[0][2] and "solo oggi" in runs[0][2]
    assert svc.hub.sent == []                                                 # niente proposta: l'ha fatto
    assert svc.autonomy.records == [("proactive.act", "Pioggia e allenamento", "done", 7)]


async def test_senza_autorizzazione_resta_una_proposta(env):
    svc, eng, _ = env
    svc.overview = FakeOverview(RAINY)
    svc.brain = FakeBrain("Piove, ti preparo il chiuso?")
    svc.autonomy = FakeAutonomy(False)
    svc.run_initiative = None
    assert await eng.tick(at(TODAY, 9))
    assert svc.hub.sent and svc.hub.sent[0][1]["payload"]["suggestion"]


# --------------------------------------------------------------------------- email senza risposta
class FakeGmail:
    def __init__(self, replied: bool):
        self.replied, self.queries = replied, []

    async def search(self, uid, query, n):
        self.queries.append(query)
        return [{"id": "r1"}] if self.replied else []


async def _important_mail(svc, days_ago: int):
    ts = int((at(TODAY, 10) - timedelta(days=days_ago)).timestamp() * 1000)
    await svc.store.log_event(UID, "mail.important", {"id": "m1", "from": "uffici@comune.it", "name": "Comune",
                                                      "subject": "Pratica 42: documenti mancanti"}, ts=ts)


async def test_email_importante_senza_risposta(env):
    svc, eng, _ = env
    gmail = FakeGmail(replied=False)
    svc.google = type("G", (), {"enabled": True, "gmail": gmail})()
    await _important_mail(svc, 4)
    sent = await eng.tick(at(TODAY, 10))
    assert sent == [(UID, "mail_unanswered:m1")]
    p = svc.hub.sent[0][1]["payload"]
    assert "Comune" in p["text"] and "Pratica 42" in p["text"] and "bozza" in p["suggestion"]["accept"]
    assert gmail.queries[0].startswith("in:sent to:uffici@comune.it after:")


async def test_email_con_risposta_o_troppo_recente(env):
    svc, eng, _ = env
    svc.google = type("G", (), {"enabled": True, "gmail": FakeGmail(replied=True)})()
    await _important_mail(svc, 4)
    assert await eng.tick(at(TODAY, 10)) == []
    svc.google.gmail = FakeGmail(replied=False)
    await svc.store.log_event(UID, "mail.important", {"id": "m2", "from": "a@b.it", "subject": "x"},
                              ts=int(at(TODAY, 9).timestamp() * 1000))
    assert await eng.tick(at(TODAY + timedelta(days=1), 10)) == [(UID, "mail_unanswered:m1")]


# --------------------------------------------------------------------------- riflessione
GOOD = json.dumps({"proponi": True, "titolo": "Sciopero e dentista",
                   "messaggio": "Domani c'è sciopero dei mezzi e alle 9 ha il dentista in centro: prenoto un taxi?",
                   "richiesta": "Domani c'è sciopero e alle 9 ho il dentista: trovami un taxi per le 8:30.",
                   "pulsante": "Sì, taxi", "esperto": "concierge"})


def test_risposta_del_modello_controllata():
    ex = {"concierge", "agenda"}
    assert rf.valid(rf.parse("Ecco: " + GOOD + " fine"), ex)["expert"] == "concierge"
    assert rf.valid(rf.parse('{"proponi": false}'), ex) is None
    assert rf.valid(rf.parse("non è JSON"), ex) is None
    bad = json.loads(GOOD)
    assert rf.valid({**bad, "esperto": "astrologo"}, ex) is None
    assert rf.valid({**bad, "messaggio": "Senza domanda."}, ex) is None
    assert rf.valid({**bad, "messaggio": "x?" * 200}, ex) is None
    assert rf.slot_now(9 * 60) == "mattino" and rf.slot_now(12 * 60) is None


async def test_riflessione_una_volta_per_finestra(env):
    svc, eng, _ = env
    svc.overview = FakeOverview(BASE)
    svc.registry.experts = {"concierge": None, "agenda": None}
    svc.brain = FakeBrain(GOOD)
    sent = await eng.tick(at(TODAY, 9))
    assert sent == [(UID, f"riflessione:{TODAY}:mattino")]
    p = svc.hub.sent[0][1]["payload"]
    assert p["text"].startswith("Domani c'è sciopero") and p["suggestion"]["rule"] == "riflessione"
    assert "QUADRO DELLA GIORNATA" in svc.brain.calls[0]
    assert await eng.tick(at(TODAY, 9, 30)) == [] and len(svc.brain.calls) == 1   # una sola chiamata
    assert await eng.tick(at(TODAY, 12)) == [] and len(svc.brain.calls) == 1      # fuori finestra


async def test_riflessione_niente_da_dire(env):
    svc, eng, _ = env
    svc.overview = FakeOverview(BASE)
    svc.registry.experts = {"concierge": None}
    svc.brain = FakeBrain('{"proponi": false}')
    assert await eng.tick(at(TODAY, 17, 30)) == [] and len(svc.brain.calls) == 1
    assert await eng.tick(at(TODAY, 17, 45)) == [] and len(svc.brain.calls) == 1
