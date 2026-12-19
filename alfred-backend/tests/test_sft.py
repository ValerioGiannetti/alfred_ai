"""Esportazione dei dataset (anonimizzazione, formato chat, divisione) e regole del banco di prova."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from alfred_agents.brain import make_trace
from alfred_agents.sft import (Anonymizer, Gate, build, combine, is_test, judge_input, parse_verdict, split_final,
                               split_first_action, to_chat)
from alfred_agents.store import Store
from alfred_agents.traces import TraceStore

ROOT = Path(__file__).resolve().parents[1]


def _row(i, expert="cuoco", rating=None, signal=None, error=None, reply="Pasta al pomodoro, 20 minuti."):
    tr = make_trace("Sei il cuoco di Alfred.", expert, "qwen/qwen3.8-27b", [
        HumanMessage(content="Valerio chiede: cosa cucino stasera? Scrivimi a valerio.rossi@gmail.com o al 347 123 4567"),
        AIMessage(content="", tool_calls=[{"id": "c1", "name": "pantry_for_recipes", "args": {"note": "per Valerio"}}]),
        ToolMessage(content="pasta, pomodori", tool_call_id="c1"),
        AIMessage(content=reply)])
    return {"id": f"t{i}", "expert": expert, "model": tr["model"], "prompt": tr["prompt"], "messages": tr["messages"],
            "rating": rating, "signal": signal, "error": error, "user_id": "u"}


def test_anonimizzazione():
    a = Anonymizer(["Valerio", "Rossi"])
    t = a.text("Valerio Rossi, via Garibaldi 12, valerio@x.it, +39 347 123 4567, IBAN IT60X0542811101000000123456, "
               "CF RSSVLR80A01H501U")
    for secret in ("Valerio", "Rossi", "Garibaldi", "valerio@x.it", "347", "IT60X0542811101000000123456",
                   "RSSVLR80A01H501U"):
        assert secret not in t, secret
    assert a.text("Valerio") == a.text("valerio") == "Marco"          # stabile: sempre lo stesso nome finto
    assert a.value({"to": ["Valerio"], "n": 3}) == {"to": ["Marco"], "n": 3}


def test_formato_chat_con_tool():
    msgs = to_chat(_row(1), Anonymizer(["Valerio"]))
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "tool", "assistant"]
    assert "Valerio" not in json.dumps(msgs) and "gmail" not in json.dumps(msgs)
    call = msgs[2]["tool_calls"][0]
    assert call["function"]["name"] == "pantry_for_recipes" and json.loads(call["function"]["arguments"]) == {
        "note": "per Marco"}
    assert msgs[3] == {"role": "tool", "tool_call_id": "c1", "content": "pasta, pomodori"}
    assert split_first_action(msgs)[1] == "pantry_for_recipes"
    conv, ref = split_final(msgs)
    assert ref == "Pasta al pomodoro, 20 minuti." and conv[-1]["role"] == "tool"


def test_build_qualita_divisione_e_mix():
    rows = [_row(i) for i in range(200)] + [_row(900, rating=-1), _row(901, signal="corrected"), _row(902, error="X"),
                                           _row(903, expert="pratiche"), _row(904, reply="")]
    rows += [_row(1000 + i, expert="alfred", reply="Buonasera.") for i in range(50)]
    ex = build(rows, Anonymizer(), "ok", test_pct=10, exclude={"pratiche"}, mix_general=0.2)
    n_train = sum(1 for x in ex.train["cuoco"] if x["meta"]["expert"] == "cuoco")
    n_test = len(ex.test["cuoco"])
    assert n_train + n_test == 200 and 5 <= n_test <= 40
    assert sum(1 for x in ex.train["cuoco"] if x["meta"]["expert"] == "alfred") == int(n_train * 0.2)
    assert dict(ex.skipped) == {"bad": 3, "escluso": 1, "incompleto": 1}
    assert all(not is_test(x["meta"]["id"], 10) for x in ex.train["cuoco"])            # stabile per id
    assert build(rows, Anonymizer(), "good").train == {}                                # nessun 👍 → niente


def test_giudice_e_soglia():
    assert parse_verdict('{"migliore": "B", "motivo": "…"}') == "B"
    assert parse_verdict('{"migliore": "pari"}') == parse_verdict("boh") == "pari"
    assert combine("A", "B") == "win" and combine("B", "A") == "loss"        # coerente nei due ordini
    assert combine("A", "A") == "tie"                                         # preferisce sempre la prima: pari
    assert "[risultato tool] pasta" in judge_input(to_chat(_row(1))[:-1], "x", "y")
    g = Gate()
    assert g.passed(wins=10, ties=15, n=50, tool_ok=46, tool_n=50)
    assert not g.passed(wins=10, ties=10, n=50, tool_ok=50, tool_n=50)      # 40% < 50%
    assert not g.passed(wins=40, ties=0, n=50, tool_ok=40, tool_n=50)       # tool 80% < 90%


async def test_script_esportazione(tmp_path):
    db = tmp_path / "alfred.sqlite3"
    store = await Store(str(db)).open()
    await store.update_profile("u", {"name": "Valerio"})
    ts = TraceStore(store.db)
    await ts.setup()
    for i in range(30):
        r = _row(i)
        await ts.add(r["id"], "u", "cuoco", "cosa cucino?", r["messages"][-1]["data"]["content"],
                     {"prompt": r["prompt"], "model": r["model"], "messages": r["messages"]})
    await store.close()
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "export_sft.py"), "--out", str(tmp_path / "sft")],
                         env={"ALFRED_DB": str(db), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True,
                         cwd=ROOT)
    assert out.returncode == 0, out.stderr
    train = (tmp_path / "sft" / "cuoco" / "train.jsonl").read_text()
    test = (tmp_path / "sft" / "cuoco" / "test.jsonl").read_text()
    assert len(train.splitlines()) + len(test.splitlines()) == 30
    assert "Valerio" not in train + test and "Marco" in train
    assert json.loads((tmp_path / "sft" / "stats.json").read_text())["experts"]["cuoco"]["train"] > 0


def _export_module():
    import importlib.util
    path = Path(__file__).resolve().parents[1] / "scripts" / "export_sft.py"
    spec = importlib.util.spec_from_file_location("export_sft", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_export_esclude_email_e_salute_per_default():
    m = _export_module()
    ex, warn = m.resolve_exclude(None, None)
    assert ex == {"pratiche", "comunicazioni", "briefing", "nutritionist", "personal_trainer"} and warn == []
    ex, warn = m.resolve_exclude(None, {"cuoco"})
    assert "nutritionist" in ex and warn == []
    # chiesto per nome: entra, con l'avviso; pratiche mai
    ex, warn = m.resolve_exclude(None, {"nutritionist", "pratiche"})
    assert "nutritionist" not in ex and "pratiche" in ex
    assert len(warn) == 1 and "salute" in warn[0] and "Secure Cloud" in warn[0]
    # --exclude esplicito sostituisce i predefiniti, ma pratiche resta fuori
    ex, warn = m.resolve_exclude("cuoco", None)
    assert ex == {"cuoco", "pratiche"} and len(warn) == 4
    ex, _ = m.resolve_exclude("", None)
    assert ex == {"pratiche"}
