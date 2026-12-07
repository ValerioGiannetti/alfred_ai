"""Router locale (modello nostro): caratteristiche, decisione, salvataggio, collegamento al router LLM."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from langchain_core.messages import AIMessage, HumanMessage

from alfred_agents import router_model as rm
from alfred_agents.store import Store
from tests.test_router_flow import FakeRouter, brain

LABELS = ["agenda", "concierge", "alfred"]
DATA = [("Cosa ho in agenda domani?", ["agenda"]), ("Fissami una riunione lunedì", ["agenda"]),
        ("Sposta l'appuntamento di giovedì", ["agenda"]), ("Quando sono libero venerdì?", ["agenda"]),
        ("Trovami un ristorante giapponese", ["concierge"]), ("Prenota un tavolo per due", ["concierge"]),
        ("Un bar per l'aperitivo stasera", ["concierge"]), ("C'è un concerto sabato?", ["concierge"]),
        ("Ciao Alfred, come stai?", []), ("Grazie mille", []), ("Chi era Dante?", []), ("Buonanotte", [])]


def _model(tmp_path: Path, ready=True) -> Path:
    x = rm.ngram_features([t for t, _ in DATA])
    y = np.zeros((len(DATA), len(LABELS)), dtype=np.float32)
    for i, (_, e) in enumerate(DATA):
        for lab in e or ["alfred"]:
            y[i, LABELS.index(lab)] = 1
    w, b = rm.train_logreg(x, y)
    path = tmp_path / "router_model.npz"
    rm.RouterModel(LABELS, w, b, False, None, {"examples": len(DATA), "ready": ready}).save(path)
    return path


def test_ngrammi_robusti_ai_refusi_e_agli_accenti():
    a, b, c = rm.ngram_features(["Cosa ho in agenda giovedì?", "cosa ho in agneda giovedi", "ricetta della torta"])
    assert float(a @ b) > 0.6 > float(a @ c)
    assert rm.normalize("Perché è GIÙ?!") == "perche e giu"


def test_decisione_soglie_e_combinazioni():
    p = np.array([0.97, 0.05, 0.02])
    assert rm.decide(LABELS, p, 0.85, 0.9, "cosa ho domani").confident
    assert not rm.decide(LABELS, np.array([0.7, 0.1, 0.1]), 0.85, 0.9).confident          # sotto soglia
    assert not rm.decide(LABELS, np.array([0.9, 0.75, 0.0]), 0.85, 0.9).confident         # due esperti
    combo = rm.decide(LABELS, p, 0.85, 0.9, "Prenota il ristorante e mettilo in agenda")
    assert not combo.confident and combo.reason == "forse due richieste"
    none = rm.decide(LABELS, np.array([0.1, 0.1, 0.95]), 0.85, 0.9)
    assert none.experts == [] and none.confident
    assert not rm.decide(LABELS, np.array([0.1, 0.1, 0.8]), 0.85, 0.9).confident         # "nessuno" incerto


async def test_salva_carica_e_prevede(tmp_path):
    lr = rm.LocalRouter(_model(tmp_path), "on")
    assert lr.active and lr.decides and lr.model.meta["examples"] == len(DATA)
    p = await lr.predict("Fissami una riunione domani")
    assert p.experts == ["agenda"]
    follow = await lr.predict("sì, fissami la riunione", after_question=True)
    assert not follow.confident and follow.reason == "risposta a un messaggio precedente"
    assert not rm.LocalRouter(_model(tmp_path, ready=False), "on").decides               # non ha passato le prove
    assert not rm.LocalRouter(tmp_path / "manca.npz", "on").active


async def test_router_con_modello_locale(tmp_path):
    store = await Store(str(tmp_path / "a.db")).open()
    try:
        log = rm.RouterLog(store.db)
        await log.setup()
        path = _model(tmp_path)
        # shadow: decide il modello grande, si registra anche la previsione locale
        fr = FakeRouter([{"expert": "agenda", "task": "riunione"}])
        b = brain(fr)
        b.local_router, b.route_log = rm.LocalRouter(path, "shadow"), log
        r = await b.route([HumanMessage(content="Fissami una riunione lunedì alle 10")], "ctx")
        assert [a.expert for a in r.assignments] == ["agenda"] and fr.calls == 1
        # on + modello pronto + sicuro: niente chiamata al modello grande
        fr2 = FakeRouter()
        b2 = brain(fr2)
        b2.local_router, b2.route_log = rm.LocalRouter(path, "on"), log
        r = await b2.route([HumanMessage(content="Fissami una riunione lunedì alle 10")], "ctx")
        assert [(a.expert, a.task) for a in r.assignments] == [("agenda", "Fissami una riunione lunedì alle 10")]
        assert fr2.calls == 0
        # risposta a una domanda di Alfred: decide il modello grande anche in modalità on
        fr3 = FakeRouter([{"expert": "agenda", "task": "conferma"}])
        b3 = brain(fr3)
        b3.local_router, b3.route_log = rm.LocalRouter(path, "on"), log
        hist = [HumanMessage(content="Fissami una riunione"), AIMessage(content="Per che giorno?"),
                HumanMessage(content="Fissami la riunione lunedì")]
        await b3.route(hist, "ctx")
        assert fr3.calls == 1
        rows = await log.rows()
        assert [r["source"] for r in rows] == ["llm", "local", "llm"]
        assert rows[0]["local_experts"] == ["agenda"] and rows[0]["experts"] == ["agenda"]
        assert rows[2]["after_question"] == 1
    finally:
        await store.close()
