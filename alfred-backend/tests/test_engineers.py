"""Ingegneri elettrico, informatico e biochimico: strumenti verificati, problemi generati, premi."""
from __future__ import annotations

import asyncio
import json
import math

import pytest

from alfred_agents.experts import biochem, catalog, elec
from alfred_agents.experts.problems import solution_text
from alfred_agents.experts.verify import check_answer


# ------------------------------------------------------------------ elettrica
def test_circuito_dc_partitore_e_opamp():
    r = elec.dc_report("V1 in 0 DC 12\nR1 in out 10k\nR2 out 0 4.7k")
    assert r["tensioni_nodi_V"]["out"] == pytest.approx(12 * 4.7 / 14.7, rel=1e-6)
    assert r["componenti"]["V1"]["P_erogata_W"] == pytest.approx(12 ** 2 / 14.7e3, rel=1e-5)
    amp = elec.dc_report("V1 p 0 DC 0.1\nE1 o 0 p n 1e6\nR1 o n 10k\nR2 n 0 1k")    # non invertente, G = 11
    assert amp["tensioni_nodi_V"]["o"] == pytest.approx(1.1, rel=1e-4)
    ind = elec.dc_report("I1 0 a DC 2m\nR1 a 0 1k\nL1 a b 1m\nR2 b 0 1k")
    assert ind["componenti"]["L1"]["I_A"] == pytest.approx(0.001)


def test_circuito_ac_rc():
    fc = 1 / (2 * math.pi * 1e3 * 100e-9)
    r = elec.ac_report("V1 in 0 AC 1\nR1 in out 1k\nC1 out 0 100n", "out", 10, 1e5, 300)
    assert r["f_meno3dB_Hz"] == pytest.approx(fc, rel=0.01)
    with pytest.raises(ValueError):
        elec.parse_netlist("Q1 a b c")


def test_formule_elettriche():
    assert elec.led_resistor(5, 2, 10)["R_calcolata_ohm"] == pytest.approx(300)
    assert elec.nearest_e(4.8e3)["piu_vicino"] == pytest.approx(4700)
    d = elec.divider(5, 3.3)
    assert abs(d["errore_percento"]) < 1
    assert elec.cable_section(30, 16)["sezione_minima_mm2"] == 2.5
    assert elec.power_ac(400, 10, 0.9, "trifase")["P_W"] == pytest.approx(math.sqrt(3) * 400 * 10 * 0.9, rel=1e-6)


# ------------------------------------------------------------------ biochimica
def test_biochimica():
    assert biochem.molar_mass("CuSO4·5H2O")["massa_molare_g_mol"] == pytest.approx(249.68, abs=0.05)
    assert biochem.molar_mass("Ca(OH)2")["massa_molare_g_mol"] == pytest.approx(74.09, abs=0.02)
    assert biochem.solution_mass(0.15, 500, formula="NaCl")["grammi"] == pytest.approx(4.383, abs=0.002)
    assert biochem.dilution(10, None, 1, 50)["v1"] == pytest.approx(5)
    assert biochem.buffer_ph("fosfato", 0.06, 0.04)["pH"] == pytest.approx(7.2 + math.log10(1.5), abs=1e-3)
    S = [0.5, 1, 2, 5, 10, 20, 50]
    fit = biochem.fit_michaelis_menten(S, [10 * s / (2 + s) for s in S])
    assert fit["Km"] == pytest.approx(2) and fit["Vmax"] == pytest.approx(10)
    sites = biochem.dna_tools("GAATTCAAAGGATCCAAAGAATTC", "restrizione", enzymes=["EcoRI", "BamHI"])
    assert sites["tagliano_una_volta"] == ["BamHI"] and len(sites["siti"]["EcoRI"]) == 2
    assert biochem.dna_tools("ATGGCCATTGTAATGGGC", "traduci")["proteina"] == "MAIVMG"
    assert 3900 < biochem.protein_tools("MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQ")["massa_Da"] < 4000


# ------------------------------------------------------------------ informatica
def test_codice_con_test_e_sandbox():
    from alfred_agents.experts.tools_informatica import code_run, sql_run
    ok = json.loads(asyncio.run(code_run.ainvoke({"code": "def f(x):\n    return x * 2\n",
                                                  "tests": ["assert f(2) == 4", "assert f(3) == 7"]})))
    assert ok["superati"] == 1 and ok["totali"] == 2 and ok["dettagli"][1]["esito"] == "fallito"
    bad = json.loads(asyncio.run(code_run.ainvoke({"code": "import os\ndef f():\n    return 1\n",
                                                   "tests": ["assert f() == 1"]})))
    assert bad["esito"] == "errore" and "permess" in bad["errore"]
    sneaky = json.loads(asyncio.run(code_run.ainvoke({"code": "import random\ndef f():\n    return random._os\n",
                                                      "tests": ["assert f()"]})))
    assert sneaky["esito"] == "errore"
    q = json.loads(asyncio.run(sql_run.ainvoke({"ddl": "create table t(a int); insert into t values (1),(2);",
                                                "query": "select sum(a) from t"})))
    assert q["righe"] == [[3]]
    att = json.loads(asyncio.run(sql_run.ainvoke({"ddl": "create table t(a);",
                                                  "query": "attach database 'x.db' as x; select 1"})))
    assert att["esito"] == "errore"


# ------------------------------------------------------------------ problemi e premi
@pytest.mark.parametrize("domain", ["elettrica", "biochimica"])
def test_problemi_numerici_verificati(domain):
    d = catalog.get(domain)
    names = {t.name for t in d.tools}
    for p in d.generate(150, seed=1) + d.generate(30, seed=2, heldout=True):
        assert check_answer(solution_text(p), p.answer, p.unit, p.rel_tol)["ok"], (p.family, p.question)
        assert all(name in names for name, _ in p.tools)
        assert catalog.reward_for(p, solution_text(p)) == 1.0
        assert catalog.reward_for(p, "Risposta: 1e9 kg") <= 0.1


def test_problemi_di_codice_e_premio():
    d = catalog.get("informatica")
    ps = d.generate(12, seed=3)
    assert {p.kind for p in ps} == {"codice"}
    for p in ps[:6]:
        ref = p.tools[0][1]["code"]
        assert catalog.reward_for(p, f"Idea.\n```python\n{ref}\n```") == 1.0
        assert catalog.reward_for(p, "nessun codice") == 0.0
        broken = ref.replace("return", "return None and", 1)
        assert catalog.reward_for(p, f"```python\n{broken}\n```") < 1.0
