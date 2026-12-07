"""Esperti ingegneri: formule, calcolatore isolato, verifica delle risposte, problemi generati, corpus con
aggiornamento continuo, biblioteca e strumenti."""
from __future__ import annotations

import asyncio
import json
import math
import time

import httpx
import pytest

from alfred_agents.experts import compute, mech
from alfred_agents.experts import corpus as cp
from alfred_agents.experts import sources as src
from alfred_agents.experts import tools as T
from alfred_agents.experts.domains import MECCANICA
from alfred_agents.experts.problems import FAMILIES, generate, solution_text
from alfred_agents.experts.update import retrain_due, run_update
from alfred_agents.experts.verify import check_answer, parse_answer, reward

E, I = 210e9, 19.43e-6


# ---------------------------------------------------------------------- formule
def test_travi_come_da_manuale():
    q, L = 5000, 6
    r = mech.beam("appoggiata", L, [mech.Load("uniform", q)], E, I)
    assert r.reactions == {"RA_N": 15000, "RB_N": 15000}
    assert r.M_max == pytest.approx(q * L ** 2 / 8) and r.x_M_max == pytest.approx(3)
    assert r.deflection_max == pytest.approx(5 * q * L ** 4 / (384 * E * I), rel=1e-5)
    c = mech.beam("mensola", 2, [mech.Load("point", 1000, 2)], E, I)
    assert c.reactions["MA_Nm"] == pytest.approx(2000) and c.M_max == pytest.approx(2000)
    assert c.deflection_max == pytest.approx(1000 * 8 / (3 * E * I), rel=1e-5)
    a = mech.beam("appoggiata", 4, [mech.Load("point", 10000, 1)], E, I)
    assert a.reactions["RA_N"] == pytest.approx(7500) and a.M_max == pytest.approx(7500)
    b = 1   # freccia massima con carico non centrato: P b (L² − b²)^1.5 / (9√3 L E I)
    assert a.deflection_max == pytest.approx(10000 * b * (16 - b * b) ** 1.5 / (9 * math.sqrt(3) * 4 * E * I),
                                             rel=1e-4)
    m = mech.beam("appoggiata", 5, [mech.Load("moment", 4000, 0)])
    assert m.reactions["RA_N"] == pytest.approx(800) and m.M_max == pytest.approx(4000)
    with pytest.raises(ValueError):
        mech.beam("appoggiata", 3, [mech.Load("point", 1, 5)])


def test_sezioni_formule_materiali():
    s = mech.section_mm("rect", b=50, h=100)
    assert s.Ix == pytest.approx(50 * 100 ** 3 / 12) and s.Wx == pytest.approx(50 * 100 ** 2 / 6)
    t = mech.section_mm("tube", D=60.3, t=3.2)
    assert t.A == pytest.approx(math.pi * (60.3 ** 2 - 53.9 ** 2) / 4)
    i = mech.section_mm("I", h=200, b=100, tw=5.6, tf=8.5)
    assert 18e6 < i.Ix < 19.5e6           # IPE 200 da tabella: 19,43·10⁶ mm⁴ (con i raccordi)
    assert mech.euler_buckling(E, 1e-6, 2, 1) == pytest.approx(math.pi ** 2 * E * 1e-6 / 4)
    assert mech.thin_vessel(1e6, 0.1, 0.005)["sigma_hoop_Pa"] == pytest.approx(20e6)
    assert mech.von_mises(100, 0, 50) == pytest.approx(math.sqrt(100 ** 2 + 3 * 50 ** 2))
    assert mech.shaft_power_torque(5000, 1450) == pytest.approx(32.93, rel=1e-3)
    assert mech.material("s 355")["fy"] == 355e6 and "EN 10025" in mech.material("S355")["fonte"]
    with pytest.raises(KeyError):
        mech.material("unobtainium")


# ---------------------------------------------------------------------- calcolatore isolato
def test_calcolatore_con_unita_e_recinto():
    r = compute.run("F = 12 * kN\nA = pi * (20 * mm)**2 / 4\n(F / A).to(MPa)")
    assert r["risultato"]["unita"] == "MPa" and r["risultato"]["valore"] == pytest.approx(38.197, rel=1e-4)
    assert compute.run("x = symbols('x')\nsolve(Eq(x**2 - 4, 0), x)")["risultato"] == "[-2, 2]"
    for bad, why in (("import os", "Import"), ("().__class__", "attributo"), ("open('/etc/passwd')", "open"),
                     ("x = 10**10**10", "annidate"), ("x = 2**100000", "esponente"), ("y = z + 1", "sconosciuto"),
                     ("__import__('os')", "non permess"), ("lambda: 1", "Lambda")):
        assert why in compute.run(bad)["errore"], bad


# ---------------------------------------------------------------------- verifica delle risposte
@pytest.mark.parametrize("text,exp,unit,ok", [
    ("bla\nRisposta: 12,5 kN·m", 12.5, "kN*m", True),
    ("Answer: 12500 N*m", 12.5, "kN*m", True),
    ("**Risposta:** 4,81 mm", 0.00481, "m", True),
    ("Risposta: 1,2 × 10^5 Pa", 0.12, "MPa", True),
    ("Risposta: 1 234,5 N", 1234.5, "N", True),
    ("Risposta: 0,2478 N/mm", 0.2478, "N/mm", True),
    ("Risposta: 7 bulloni", 7, "", True),
    ("Risposta: 13 kN", 12.5, "kN", False),
    ("Risposta: 5 kg", 5, "m", False),
    ("Il risultato è 12,5", 12.5, "kN", False),
])
def test_verifica(text, exp, unit, ok):
    assert check_answer(text, exp, unit)["ok"] is ok


def test_premio():
    assert reward("Risposta: 10 kN", 10, "kN") == 1.0
    assert reward("Risposta: 11 kN", 10, "kN") == 0.1
    assert reward("non lo so", 10, "kN") == 0.0
    assert parse_answer("Risposta: 3\nRisposta: 4 m").value == 4     # vale l'ultima


# ---------------------------------------------------------------------- problemi generati
def test_problemi_verificabili_e_riproducibili():
    ps = generate(600, seed=1)
    assert {p.family for p in ps} == set(FAMILIES)
    assert {p.lang for p in ps} == {"it", "en"}
    assert all(check_answer(solution_text(p), p.answer, p.unit, p.rel_tol)["ok"] for p in ps)
    assert [p.id for p in generate(50, seed=9)] == [p.id for p in generate(50, seed=9)]
    held = generate(100, seed=2, heldout=True)
    assert all(p.heldout for p in held) and not any(p.heldout for p in ps)
    train_q = {p.question.split("{")[0][:40] for p in ps}
    assert any(h.question[:40] not in train_q for h in held)


def test_gli_strumenti_dei_problemi_danno_la_risposta():
    tools = {t.name: t for t in T.MECH_TOOLS}
    for p in generate(60, seed=5):
        if p.family not in ("ss_point", "ss_udl", "cantilever", "buckling", "spring", "conduction"):
            continue
        out = json.loads(asyncio.run(tools[p.tools[-1][0]].ainvoke(p.tools[-1][1])))
        assert "rrore" not in json.dumps(out)


# ---------------------------------------------------------------------- corpus
LONG_IT = ("La trave è un elemento strutturale che lavora principalmente a flessione. Nella scienza delle "
           "costruzioni si studia il comportamento della trave con le ipotesi di Eulero e Bernoulli, per cui le "
           "sezioni piane restano piane e ortogonali all'asse deformato. ") * 6
LONG_EN = ("The shaft transmits torque from the motor to the gearbox and must be sized for the combined effect of "
           "torsion and bending, with a safety factor that accounts for fatigue and stress concentrations at the "
           "keyways. ") * 6


def test_pulizia_e_filtri():
    text = "\n".join(["Capitolo 3 – Travi", "12", LONG_IT, "Capitolo 3 – Travi", "13", "Capitolo 3 – Travi",
                      "14", "Capitolo 3 – Travi", "defor-\nmazione"])
    c = cp.clean_text(text)
    assert "Capitolo 3" not in c and "\n12\n" not in c and "deformazione" in c
    assert cp.quality(LONG_IT) is None and cp.detect_lang(LONG_IT) == "it"
    assert cp.quality("troppo poco") == "troppo corto"
    assert "simboli" in cp.quality("| 1 | 2 | 3 |\n" * 80)
    assert "lingua" in cp.quality(("Der Balken ist ein Bauteil, das auf Biegung beansprucht wird und die Lasten "
                                   "zu den Auflagern leitet. ") * 10)
    pieces = cp.chunks("\n\n".join([LONG_IT, LONG_EN, LONG_IT]))
    assert len(pieces) >= 3 and all(80 <= len(x) <= 1400 for x in pieces)


def test_archivio_aggiornamenti_doppioni_e_addestramenti(tmp_path):
    st = cp.CorpusStore(tmp_path)
    d = cp.Doc(id="wiki:it:1", source="wikipedia", title="Trave", text=LONG_IT, version="1")
    assert st.upsert("meccanica", d) == "new"
    assert st.upsert("meccanica", d) == "same"
    assert st.upsert("meccanica", cp.Doc(id="altro", source="miei", text=LONG_IT)) == "duplicate"
    quasi = LONG_IT.replace("principalmente", "soprattutto", 1)
    assert st.upsert("meccanica", cp.Doc(id="quasi", source="miei", text=quasi)) == "duplicate"
    assert st.upsert("meccanica", cp.Doc(id="corto", source="miei", text="ciao")).startswith("scartato")
    assert st.upsert("meccanica", cp.Doc(id="wiki:it:1", source="wikipedia", title="Trave",
                                         text=LONG_IT + " Nuova sezione sulle travi continue. " * 20,
                                         version="2")) == "updated"
    assert st.version("wiki:it:1") == "2"
    assert st.upsert("meccanica", cp.Doc(id="en:1", source="openstax", text=LONG_EN)) == "new"
    s = st.stats("meccanica")
    assert s["documenti"] == 2 and s["nuovi_token"] == s["token"] and s["ultimo_addestramento"] is None
    n = st.mark_trained("meccanica", "run1", ["wiki:it:1"])
    s = st.stats("meccanica")
    assert n > 0 and s["nuovi_documenti"] == 1 and s["ultimo_addestramento"]["run"] == "run1"
    # un documento aggiornato dopo l'addestramento torna "nuovo"
    st.upsert("meccanica", cp.Doc(id="wiki:it:1", source="wikipedia", title="Trave",
                                  text=LONG_IT + " Aggiunta sulle travi Gerber. " * 30, version="3"))
    assert st.stats("meccanica")["nuovi_documenti"] == 2


def test_quando_riaddestrare():
    now = time.time()
    assert retrain_due({"token": 5, "nuovi_token": 5}, 100, 60, now)[0] is False
    assert retrain_due({"token": 200, "nuovi_token": 200}, 100, 60, now)[0] is True
    last = {"run": "r", "started": now - 10 * 86400, "tokens": 1}
    assert "giorni" in retrain_due({"token": 500, "nuovi_token": 300, "ultimo_addestramento": last}, 100, 60, now)[1]
    last["started"] = now - 90 * 86400
    assert retrain_due({"token": 500, "nuovi_token": 300, "ultimo_addestramento": last}, 100, 60, now)[0] is True
    assert retrain_due({"token": 500, "nuovi_token": 50, "ultimo_addestramento": last}, 100, 60, now)[0] is False


# ---------------------------------------------------------------------- fonti (rete finta)
ARXIV_XML = """<?xml version="1.0"?>
<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><ListRecords>
<record><metadata><arXiv xmlns="http://arxiv.org/OAI/arXiv/">
 <id>2501.00001</id><created>2025-01-02</created><title>Fatigue of welded steel beams</title>
 <categories>physics.app-ph</categories><license>http://creativecommons.org/licenses/by/4.0/</license>
 <abstract>We study the fatigue life of welded steel beams under cyclic bending loads and propose a new model.</abstract>
</arXiv></metadata></record>
<record><metadata><arXiv xmlns="http://arxiv.org/OAI/arXiv/">
 <id>2501.00002</id><title>Dark matter halos</title><categories>astro-ph.CO</categories>
 <abstract>Unrelated.</abstract></arXiv></metadata></record>
<record><metadata><arXiv xmlns="http://arxiv.org/OAI/arXiv/">
 <id>2501.00003</id><title>Turbulent heat transfer in pipes</title><categories>physics.flu-dyn</categories>
 <license>http://arxiv.org/licenses/nonexclusive-distrib/1.0/</license>
 <abstract>Turbulent flow and heat transfer in heated pipes at high Reynolds numbers.</abstract></arXiv></metadata></record>
<resumptionToken></resumptionToken></ListRecords></OAI-PMH>"""


def _http(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_arxiv_solo_disciplina_e_licenze_aperte(tmp_path, monkeypatch):
    monkeypatch.setattr(src.Arxiv, "pause", 0)
    pdf_requests = []

    def handler(req: httpx.Request):
        if "oai2" in str(req.url):
            return httpx.Response(200, content=ARXIV_XML.encode())
        pdf_requests.append(str(req.url))
        return httpx.Response(404)
    st = cp.CorpusStore(tmp_path)
    docs = list(src.Arxiv().fetch(st, MECCANICA, _http(handler), 10))
    ids = [d.id for d in docs]
    assert ids[:2] == ["arxiv:2501.00001", "arxiv:2501.00003"] and set(ids) == set(ids[:2])
    assert pdf_requests and all("2501.00001" in u for u in pdf_requests)   # PDF solo con licenza aperta
    assert docs[1].license == "riassunto arXiv (CC0)"


def test_wikipedia_solo_revisioni_nuove(tmp_path, monkeypatch):
    monkeypatch.setattr(src.Wikipedia, "pause", 0)
    calls = {"extracts": 0}

    def handler(req: httpx.Request):
        p = dict(req.url.params)
        if p.get("list") == "categorymembers":
            return httpx.Response(200, json={"query": {"categorymembers": [{"ns": 0, "pageid": 7, "title": "Trave"}]}})
        if p.get("prop") == "info":
            return httpx.Response(200, json={"query": {"pages": [{"pageid": 7, "title": "Trave", "lastrevid": 99}]}})
        calls["extracts"] += 1
        return httpx.Response(200, json={"query": {"pages": [{"extract": LONG_IT + "\nVoci correlate\nAltro"}]}})
    d = MECCANICA.__class__(name="meccanica", label="x", wiki={"it": ("Meccanica",)}, wiki_depth=0)
    st = cp.CorpusStore(tmp_path)
    docs = list(src.Wikipedia().fetch(st, d, _http(handler), 10))
    assert len(docs) == 1 and docs[0].version == "99" and "Voci correlate" not in docs[0].text
    st.upsert("meccanica", docs[0])
    assert list(src.Wikipedia().fetch(st, d, _http(handler), 10)) == [] and calls["extracts"] == 1


def test_openstax_e_file_dell_utente(tmp_path):
    title, text = src.cnxml_text(b"""<document xmlns="http://cnx.rice.edu/cnxml"><title>Torque</title>
        <content><para>Torque is the rotational equivalent of force.</para><list><item>lever arm</item></list>
        </content></document>""")
    assert title == "Torque" and "rotational equivalent" in text and "lever arm" in text
    st = cp.CorpusStore(tmp_path)
    (st.domain_dir("meccanica") / "miei" / "dispense.md").write_text(LONG_IT)
    docs = list(src.UserFiles().fetch(st, MECCANICA, None, 10))
    assert docs[0].id == "miei:dispense.md" and docs[0].license.startswith("privato")
    st.upsert("meccanica", docs[0])
    assert list(src.UserFiles().fetch(st, MECCANICA, None, 10)) == []     # invariato: non si rilegge


# ---------------------------------------------------------------------- biblioteca, aggiornamento, strumenti
class FakeEmbedder:
    dim = 8

    async def dense(self, texts):
        return [[float((hash(w) % 7) + 1) for w in (t.lower().split() + ["x"] * 8)[:8]] for t in texts]

    async def sparse_docs(self, texts):
        from qdrant_client import models
        out = []
        for t in texts:
            words = sorted({abs(hash(w)) % 5000 for w in t.lower().split()})
            out.append(models.SparseVector(indices=words, values=[1.0] * len(words)))
        return out

    async def sparse_query(self, text):
        return (await self.sparse_docs([text]))[0]


class FakeSource(src.Source):
    name = "finta"

    def fetch(self, store, d, http, limit):
        yield cp.Doc(id="finta:1", source="finta", title="Travi", url="https://x/1", license="CC BY", text=LONG_IT)
        yield cp.Doc(id="finta:2", source="finta", title="Alberi", url="https://x/2", license="CC BY", text=LONG_EN)


async def test_aggiornamento_biblioteca_e_strumenti(tmp_path):
    from qdrant_client import AsyncQdrantClient

    from alfred_agents.experts.library import ExpertLibrary
    lib = ExpertLibrary(AsyncQdrantClient(location=":memory:"), FakeEmbedder())
    st = cp.CorpusStore(tmp_path)
    status = await run_update(st, MECCANICA, lib, sources=[FakeSource()], http=object(), min_tokens=100,
                              min_days=60)
    assert status["fonti"]["finta"] == {"new": 2} and status["pezzi_indicizzati"] >= 2
    assert status["riaddestrare"] is True and cp.read_status(tmp_path, "meccanica")["documenti"] == 2
    hits = await lib.search("meccanica", "torque shaft gearbox keyways")
    assert hits and hits[0]["doc_id"] == "finta:2" and hits[0]["url"] == "https://x/2"
    assert await lib.search("biochimica", "torque") == []
    # secondo giro: niente di nuovo, niente da indicizzare
    again = await run_update(st, MECCANICA, lib, sources=[FakeSource()], http=object(), min_tokens=100)
    assert again["fonti"]["finta"] == {"same": 2} and again["pezzi_indicizzati"] == 0

    T.configure(library=lib, corpus_dir=str(tmp_path))
    out = await T.library_search.ainvoke({"query": "trave flessione Eulero Bernoulli"})
    assert "[1]" in out and "Travi" in out and "Cita i passi" in out
    assert json.loads(T.library_status.invoke({}))["documenti"] == 2
    T.configure(library=None, corpus_dir=None)
    assert "non disponibile" in await T.library_search.ainvoke({"query": "x"})


def test_strumenti_trave_e_formule():
    out = json.loads(T.beam_calc.invoke({
        "support": "appoggiata", "L_m": 5, "loads": [{"kind": "uniform", "value": 10}], "material": "S235",
        "section": {"shape": "I", "dims_mm": {"h": 200, "b": 100, "tw": 5.6, "tf": 8.5}}}))
    assert out["M_max_kNm"] == pytest.approx(31.25, rel=1e-3) and out["reazioni"]["RA_kN"] == pytest.approx(25)
    assert out["sfruttamento_su_fy"] > 0.5 and "γM0" in out["nota"] and out["freccia_max_mm"] > 0
    assert "Errore" in T.beam_calc.invoke({"support": "mensola", "L_m": 2,
                                           "loads": [{"kind": "point", "value": 1, "a": 3}]})
    res = json.loads(T.mech_formula.invoke({"name": "eulero", "params": {"E": 210e9, "I": 1e-6, "L": 2}}))
    assert res["risultato"] == pytest.approx(math.pi ** 2 * 210e9 * 1e-6 / 4, rel=1e-3)
    assert "servono" in T.mech_formula.invoke({"name": "eulero", "params": {"E": 1}})
    assert "355" in T.material_properties.invoke({"name": "S355"})
    assert json.loads(asyncio.run(T.calc.ainvoke({"code": "(2*kN/(10*mm2)).to(MPa)"})))["risultato"]["valore"] == 200
