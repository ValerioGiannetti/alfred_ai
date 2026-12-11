"""Laboratorio di scoperta: sandbox, verificatori dei problemi, ciclo evolutivo e missione con rapporto."""
from __future__ import annotations

import asyncio

import numpy as np
import pytest

from alfred_agents.discovery import sandbox as sb
from alfred_agents.discovery.engine import DiscoveryStore, Evolution, extract_code
from alfred_agents.discovery.problems import registry
from alfred_agents.discovery.problems import filtro, rete, staffa
from alfred_agents.store import Store

# rete di ordinamento ottima per 8 ingressi (19 comparatori, Knuth 5.3.4)
OPT8 = [[0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7], [0, 1], [2, 3], [4, 5], [6, 7], [2, 4],
        [3, 5], [1, 4], [3, 6], [1, 2], [3, 4], [5, 6]]


@pytest.mark.parametrize("code", [
    "import os\ndef solve(): return 1", "def solve():\n    return open('x').read()",
    "import numpy as np\ndef solve():\n    np.save('a', [1])", "def solve():\n    return (1).__class__",
    "import numpy\ndef solve():\n    return numpy.lib", "from subprocess import run\ndef solve(): return 1",
])
def test_sandbox_rifiuta(code):
    r = sb.run(code, timeout=3)
    assert not r["ok"] and "permess" in r["error"]


def test_sandbox_limiti_e_dati():
    assert sb.run("def solve():\n    while True:\n        pass", timeout=2)["ok"] is False
    r = sb.run("import numpy as np\ndef solve():\n    return {'a': np.arange(3), 'b': 1.5}")
    assert r["ok"] and r["result"] == {"a": [0, 1, 2], "b": 1.5}
    assert "NaN" in sb.run("def solve():\n    return float('nan')")["error"]


def test_problemi_partono_tutti():
    for pb in registry().values():
        p = pb.clean_params({})
        r = sb.run(pb.initial(p), pb.entry, pb.timeout)
        assert r["ok"], (pb.id, r)
        ev = pb.evaluate(r["result"], p)
        assert ev.feedback


def test_rete_ottima_e_rotta():
    p = rete.PROBLEM.clean_params({"n": 8})
    ok = rete.evaluate(OPT8, p)
    assert ok.valid and ok.metrics["comparatori"] == 19 and ok.metrics["profondita"] == 6
    bad = rete.evaluate(OPT8[:-1], p)
    assert not bad.valid and bad.score < 0 and bad.metrics["ingressi_non_ordinati"] > 0


def test_cerchi_vincoli():
    from alfred_agents.discovery.problems import cerchi
    p = cerchi.PROBLEM.clean_params({"n": 5})
    ok = cerchi.evaluate([[0.25, 0.25, 0.25], [0.75, 0.25, 0.25], [0.25, 0.75, 0.25], [0.75, 0.75, 0.25],
                          [0.5, 0.5, 0.1]], p)
    assert ok.valid and abs(ok.score - 1.1) < 1e-9
    over = cerchi.evaluate([[0.25, 0.25, 0.3], [0.75, 0.25, 0.25], [0.25, 0.75, 0.25], [0.75, 0.75, 0.25],
                            [0.5, 0.5, 0.1]], p)
    assert not over.valid and over.score < 0


def test_filtro_chebyshev_5_componenti():
    p = filtro.PROBLEM.clean_params({})
    net = [{"tipo": "C_parallelo", "C": 4.7e-9}, {"tipo": "L_serie", "L": 1e-5}, {"tipo": "C_parallelo", "C": 7.5e-9},
           {"tipo": "L_serie", "L": 1e-5}, {"tipo": "C_parallelo", "C": 4.7e-9}]
    ev = filtro.evaluate(net, p)
    assert ev.valid and ev.metrics["componenti"] == 5 and ev.metrics["attenuazione_min_db"] > 40
    bad = filtro.evaluate([{"tipo": "C_parallelo", "C": 4.8e-9}] + net[1:], p)       # 4,8 non è E24
    assert not bad.valid and "E24" in bad.feedback


def test_staffa_fem_vincoli():
    p = staffa.PROBLEM.clean_params({})
    nx, ny, *_ = staffa.setup(p)
    full = np.ones((ny, nx), int)
    ev = staffa.evaluate(full.tolist(), p)
    assert ev.valid and ev.score == pytest.approx(0) and 0.3 < ev.metrics["freccia_mm"] < 0.45   # 200 N
    cut = full.copy()
    cut[:, nx // 2] = 0                                         # staffa tagliata: non arriva all'incastro
    assert staffa.evaluate(cut.tolist(), p).score <= -500
    thin = np.zeros((ny, nx), int)
    thin[ny // 2, :] = 1                                        # asta da una cella: non stampabile
    ev = staffa.evaluate(thin.tolist(), p)
    assert not ev.valid and "sottili" in ev.feedback
    stl = staffa.extrude_stl(full[:4, :4].astype(np.int8), 1.0, 2.0)
    assert len(stl) == 84 + 50 * 2 * (16 + 16 + 16)             # sopra, sotto e i 16 lati esterni (2 triangoli)


def test_estrae_il_codice():
    assert extract_code("idea\n```python\ndef solve():\n    return 1\n```") == "def solve():\n    return 1\n"
    assert extract_code("niente codice") is None


def _scripted_llm(programs):
    it = iter(programs)

    async def llm(msgs):
        assert "## Problema" in msgs[1]["content"] and "solve()" in msgs[0]["content"]
        try:
            return f"Provo così.\n```python\n{next(it)}```"
        except StopIteration:
            return "non so"
    return llm


async def test_evoluzione_trova_la_rete_ottima(tmp_path):
    store = await Store(str(tmp_path / "a.db")).open()
    ds = DiscoveryStore(store.db)
    await ds.setup()
    p = rete.PROBLEM.clean_params({"n": 8})
    rid = await ds.create("u", "rete", p, None, 6, None)
    progs = ["def solve():\n    return [[0, 1]]\n",                            # non ordina
             "def solve():\n    return " + repr(OPT8 + [[0, 1]]) + "\n",        # valida, 20 comparatori
             "import os\ndef solve():\n    return []\n",                         # rifiutata dalla sandbox
             "def solve():\n    return " + repr(OPT8) + "\n"]                    # ottima
    improvements = []

    async def progress(x):
        improvements.append(x["score"])
    evo = Evolution(rete.PROBLEM, p, _scripted_llm(progs), ds, rid, iterations=6, parallel=1, islands=2,
                    progress=progress)
    reason = await evo.run()
    assert evo.best.valid and evo.best.metrics["comparatori"] == 19
    assert improvements and max(improvements) == evo.best.score
    assert any("permess" in f for f in evo.failures)
    run = await ds.get("u", rid)
    assert run["best_score"] == pytest.approx(100 - 19 - 0.6) and run["done"] >= 4 and reason
    await store.close()


async def test_missione_completa_con_rapporto_e_file(tmp_path):
    from alfred_agents.discovery.runner import DiscoveryRunner
    store = await Store(str(tmp_path / "a.db")).open()
    ds = DiscoveryStore(store.db)
    await ds.setup()
    delivered = []

    async def deliver(uid, run, text):
        delivered.append((uid, run, text))
    runner = DiscoveryRunner(ds, _scripted_llm(["def solve():\n    return " + repr(OPT8) + "\n"]),
                             str(tmp_path / "progetti"), deliver, parallel=1)
    rid, msg = await runner.start("fam_valerio", "rete", {"n": 8}, "meno comparatori", 3, 1, None)
    assert rid and msg == "ok"
    again, msg2 = await runner.start("fam_valerio", "rete", {}, None, 3, 1, None)
    assert again is None and "in corso" in msg2
    for _ in range(200):
        if delivered:
            break
        await asyncio.sleep(0.05)
    assert delivered, "la missione non ha consegnato"
    uid, run, text = delivered[0]
    assert run["status"] == "done" and "19 comparatori" in text and "ottimo noto 19" in text
    folder = tmp_path / "progetti" / "fam_valerio" / "scoperte" / f"{rid}-rete"
    assert (folder / "rapporto.md").read_text().startswith("# Scoperta") and (folder / "progressi.png").exists()
    assert (folder / "migliore.py").read_text().startswith("def solve")
    await store.close()
