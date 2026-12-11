"""Studio: lezioni, esercizi e quiz, modalità ripasso, PDF del corso e schede di esercizi."""
from __future__ import annotations

from datetime import date, timedelta

import aiosqlite
import pytest

from alfred_agents import study as st
from alfred_agents import study_pdf
from alfred_agents.tools import Turn, current_turn

TODAY = date(2026, 12, 10)
QUIZ = {"kind": "quiz", "question": "Quale non si può riassegnare?", "options": ["var", "final", "dynamic"],
        "answer_index": 1, "explanation": "final si assegna una volta", "topic_idx": 1}
OPEN = {"kind": "open", "question": "Scrivi una classe Persona con nome e saluta()",
        "solution": "```dart\nclass Persona {\n  final String nome;\n  Persona(this.nome);\n}\n```", "topic_idx": 2,
        "difficulty": 3}


@pytest.fixture
async def study(tmp_path):
    db = await aiosqlite.connect(tmp_path / "s.db")
    s = st.Study(db)
    await s.setup()
    pid = await s.create("u", "Flutter e Dart", "pubblicare un'app", "principiante", None, 30,
                         ["Variabili e tipi", "Classi", "Widget"])
    yield s, pid
    await db.close()


async def test_lezione_e_esercizi_validati(study):
    s, pid = study
    assert await s.save_lesson("u", pid, 1, "## Variabili\nUsa `final`.", ["final una volta"], ["https://dart.dev"])
    assert not await s.save_lesson("u", pid, 9, "x", [], [])            # tappa inesistente
    assert not await s.save_lesson("altro", pid, 1, "x", [], [])        # percorso di un altro
    assert (await s.lessons("u", pid))[1]["key_points"] == ["final una volta"]
    n, problems = await s.add_exercises("u", pid, [
        QUIZ, OPEN, {**QUIZ},                                            # doppione
        {"kind": "quiz", "question": "Vero o falso?", "options": ["Vero", "vero"], "answer_index": 0},
        {"kind": "quiz", "question": "Indice sbagliato", "options": ["a", "b"], "answer_index": 5},
        {"kind": "open", "question": "Senza soluzione"},
        {"kind": "boh", "question": "?"},
    ], TODAY)
    assert n == 2 and len(problems) == 5
    with pytest.raises(KeyError):
        await s.add_exercises("altro", pid, [QUIZ], TODAY)
    exs = await s.exercises("u", pid)
    assert [e["kind"] for e in exs] == ["quiz", "open"] and exs[0]["options"][1] == "final"
    assert [e["kind"] for e in await s.exercises("u", pid, [2])] == ["open"]


async def test_scatole_degli_esercizi(study):
    s, pid = study
    await s.add_exercises("u", pid, [QUIZ], TODAY)
    ex = (await s.exercises("u", pid))[0]
    await s.exercise_result("u", ex["id"], True, TODAY)
    e = (await s.exercises("u", pid))[0]
    assert e["box"] == 2 and e["due"] == (TODAY + timedelta(days=2)).isoformat() and e["right"] == 1
    await s.exercise_result("u", ex["id"], True, TODAY, advance=False)      # ripasso extra: non sposta
    assert (await s.exercises("u", pid))[0]["due"] == (TODAY + timedelta(days=2)).isoformat()
    await s.exercise_result("u", ex["id"], False, TODAY, advance=False)     # sbagliato: torna domani
    e = (await s.exercises("u", pid))[0]
    assert e["box"] == 1 and e["due"] == (TODAY + timedelta(days=1)).isoformat() and e["last_correct"] == 0
    assert await s.exercise_result("altro", ex["id"], True, TODAY) is None
    assert (await s.briefing("u", TODAY + timedelta(days=1)))["due"] == {"Flutter e Dart": 1}


async def test_modalita_ripasso(study):
    s, pid = study
    await s.save_lesson("u", pid, 1, "Lezione", ["final una volta", "const a compilazione"], [])
    await s.add_cards("u", pid, [("final?", "una volta"), ("const?", "compilazione")], TODAY, 1)
    await s.add_exercises("u", pid, [QUIZ, OPEN], TODAY)
    with pytest.raises(ValueError):
        await s.start_session("u", pid, "boh", TODAY)
    with pytest.raises(KeyError):
        await s.start_session("altro", pid, "tutto", TODAY)

    sess = await s.start_session("u", pid, "tutto", TODAY, seed=3)
    assert sorted(i["type"] for i in sess["items"]) == ["card", "card", "open", "quiz"]
    for it in sess["items"]:          # le due schede della tappa 1 sbagliate, il resto giusto
        assert await s.answer("u", sess["sessionId"], it["type"], it["id"], it["type"] != "card", TODAY)
    assert not await s.answer("u", sess["sessionId"], "card", 999, True, TODAY)
    rep = await s.finish_session("u", sess["sessionId"])
    assert rep["correct"] == 2 and rep["total"] == 4 and rep["percent"] == 50 and rep["grade"] is None
    assert rep["weak"][0]["title"] == "Variabili e tipi" and "final una volta" in rep["weak"][0]["keyPoints"]
    assert await s.finish_session("u", sess["sessionId"]) == rep                  # già chiusa: stesso rapporto
    assert not await s.answer("u", sess["sessionId"], "quiz", 1, True, TODAY)    # chiusa: niente risposte

    err = await s.start_session("u", pid, "errori", TODAY)
    assert [i["type"] for i in err["items"]] == ["card", "card"]                 # solo le sbagliate

    oggi = await s.start_session("u", pid, "oggi", TODAY)
    # il ripasso extra non conta come ripasso programmato: gli esercizi giusti restano di oggi,
    # le schede sbagliate tornano domani
    assert {i["type"] for i in oggi["items"]} == {"quiz", "open"}

    exam = await s.start_session("u", pid, "esame", TODAY)
    assert {i["type"] for i in exam["items"]} == {"quiz", "open"} and exam["timeLimitS"] == 300
    quiz = next(i for i in exam["items"] if i["type"] == "quiz")
    assert quiz["answerIndex"] == 1 and quiz["options"] == QUIZ["options"]
    await s.answer("u", exam["sessionId"], "quiz", quiz["id"], True, TODAY)
    rep = await s.finish_session("u", exam["sessionId"])
    assert rep["total"] == 2 and rep["unanswered"] == 1 and rep["grade"] == 5.0   # le saltate contano
    assert len(await s.sessions("u", pid)) == 2

    tappa = await s.start_session("u", pid, "tutto", TODAY, topics=[2])
    assert [i["type"] for i in tappa["items"]] == ["open"]


async def test_eliminare_tappa_sposta_lezioni_ed_esercizi(study):
    s, pid = study
    await s.save_lesson("u", pid, 2, "Classi", ["class"], [])
    await s.add_exercises("u", pid, [QUIZ, OPEN], TODAY)
    assert await s.delete_topic("u", pid, 1)
    assert list((await s.lessons("u", pid)).keys()) == [1]
    assert [e["topic_idx"] for e in await s.exercises("u", pid)] == [None, 1]
    assert await s.delete_path("u", pid)
    assert await s.exercises("u", pid) == [] and await s.lessons("u", pid) == {}


async def test_pdf_corso_e_scheda(study):
    s, pid = study
    await s.save_lesson("u", pid, 1, "## Variabili\nIn Dart `final` e **const**.\n\n- uno\n1. due\n\n```dart\n"
                                     "final x = 1; // <tag> & co\n```\n\n| A | B |\n|---|---|\n| è | ³ |",
                        ["final una volta"], ["https://dart.dev/language/variables"])
    await s.add_cards("u", pid, [("final?", "una volta")], TODAY, 1)
    await s.add_exercises("u", pid, [QUIZ, OPEN], TODAY)
    name, data = await s.pdf("u", pid, "corso", True, None, TODAY)
    assert data[:5] == b"%PDF-" and name.startswith("corso-Flutter-e-Dart")
    text = _text(data)
    for words in ("Flutter e Dart", "Indice", "Punti chiave", "Schede di ripasso", "Soluzioni", "Risposta B",
                  "lezione da scrivere", "Fonti"):
        assert words in text, words
    _, sheet = await s.pdf("u", pid, "esercizi", False, [2], TODAY)
    t2 = _text(sheet)
    assert "Scheda di esercizi" in t2 and "Persona" in t2 and "Quale non si può" not in t2 and "Soluzioni" not in t2
    assert await s.pdf("altro", pid) is None


def _text(pdf: bytes) -> str:
    import io

    from pypdf import PdfReader
    return " ".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)


def test_markdown_in_linea():
    m = study_pdf.inline("**a** *b* `c<d>` [x](https://e.it) 5 < 6 & 7", "Mono")
    assert "<b>a</b>" in m and "<i>b</i>" in m and 'name="Mono">c&lt;d&gt;' in m and 'href="https://e.it"' in m
    assert "5 &lt; 6 &amp; 7" in m


async def test_tool_del_tutor(study):
    s, pid = study
    st.configure(s)
    t = Turn(user_id="u", user_text="fammi esercizi", tz="Europe/Rome")
    tok = current_turn.set(t)
    try:
        out = await st.study_exercises_add.ainvoke({"path_id": pid, "topic_idx": 1, "exercises": [
            {k: v for k, v in QUIZ.items() if k != "topic_idx"},
            {"kind": "quiz", "question": "Rotto", "options": ["a"], "answer_index": 0}]})
        assert out.startswith("1 esercizi aggiunti") and "Scartati" in out
        listed = await st.study_exercises.ainvoke({"path_id": pid})
        assert "R (nascosta): B" in listed
        ex_id = (await s.exercises("u", pid))[0]["id"]
        assert await st.study_exercise_result.ainvoke({"exercise_id": ex_id, "correct": False}) == "Registrato."
        assert "Quale non" in await st.study_exercises.ainvoke({"path_id": pid, "only_wrong": True})
        assert "Lezione salvata" in await st.study_lesson_save.ainvoke(
            {"path_id": pid, "topic_idx": 1, "body": "x", "key_points": ["k"]})
        out = await st.study_pdf.ainvoke({"path_id": pid})
        assert "Mancano le lezioni delle tappe [2, 3]" in out
        assert t.study_pdf["kind"] == "corso" and t.study_pdf["pathId"] == pid
        assert "Nessun esercizio" in await st.study_pdf.ainvoke({"path_id": pid, "kind": "esercizi", "topics": [3]})
        assert "Nessuna sessione" in await st.study_progress.ainvoke({"path_id": pid})
    finally:
        current_turn.reset(tok)
        st.configure(None)


def test_ripasso_e_pdf_via_websocket(tmp_path):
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
    from alfred_agents.store import Store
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
        pid = await study.create("fam_v", "Dart", None, None, None, None, ["Variabili", "Classi"])
        await study.add_exercises("fam_v", pid, [QUIZ, OPEN], date.today())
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
        p = next_of(ws, "study.data")["payload"]["paths"][0]
        assert p["quizzes"] == 1 and p["exercises"] == 1 and p["ex_due"] == 2 and p["lessons"] == []
        send(ws, "study.update", {"op": "session_start", "pathId": p["id"], "mode": "esame"})
        sess = next_of(ws, "study.session")["payload"]
        assert sess["mode"] == "esame" and len(sess["items"]) == 2
        for it in sess["items"]:
            send(ws, "study.update", {"op": "answer", "sessionId": sess["sessionId"], "item": it["type"],
                                      "itemId": it["id"], "correct": True})
        send(ws, "study.update", {"op": "session_finish", "sessionId": sess["sessionId"]})
        rep = next_of(ws, "study.report")["payload"]
        assert rep["grade"] == 10.0
        assert next_of(ws, "study.data")["payload"]["paths"][0]["sessions"][0]["grade"] == 10.0
        send(ws, "study.update", {"op": "session_start", "pathId": 999, "mode": "tutto"})
        assert next_of(ws, "error")["payload"]["code"] == "bad_request"

        r = client.get(f"/files/study/{p['id']}.pdf?kind=esercizi&solutions=false",
                       headers={"Authorization": "Bearer t"})
        assert r.status_code == 200 and r.content[:5] == b"%PDF-" and "esercizi-Dart" in r.headers["content-disposition"]
        assert client.get(f"/files/study/{p['id']}.pdf").status_code == 401
        assert client.get("/files/study/999.pdf", headers={"Authorization": "Bearer t"}).status_code == 404
        assert client.get(f"/files/study/{p['id']}.pdf?kind=boh", headers={"Authorization": "Bearer t"}).status_code == 404
        assert client.get(f"/files/study/{p['id']}.pdf?topics=a", headers={"Authorization": "Bearer t"}).status_code == 400
