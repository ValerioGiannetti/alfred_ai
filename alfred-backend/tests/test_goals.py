"""Obiettivi lunghi (goals.py): piano con conferma, passi in background, attese di email e di date, errori,
limiti, scadenze, strumenti per l'esperto e protocollo dell'app."""
from __future__ import annotations

import time
from datetime import datetime
from zoneinfo import ZoneInfo

import aiosqlite
import pytest

from alfred_agents import assistant_tools as at
from alfred_agents import goals as gm
from alfred_agents.actions import ActionManager
from alfred_agents.tools import Turn, current_turn

UID = "fam1_marco"
TZ = ZoneInfo("Europe/Rome")
EXPERTS = {"pratiche": "Pratiche", "comunicazioni": "Comunicazioni", "viaggi": "Viaggi", "finanze": "Finanze"}


class Clock:
    def __init__(self, t: float):
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
async def store():
    db = await aiosqlite.connect(":memory:")
    s = gm.GoalStore(db, clock=Clock(time.time()))
    await s.setup()
    gm.configure(s, EXPERTS)
    yield s
    gm.configure(None)
    await db.close()


def turn(text="segui la pratica del rimborso", **kw):
    t = Turn(user_id=UID, user_text=text, tz="Europe/Rome", **kw)
    return t, current_turn.set(t)


def test_date_dei_passi():
    now = datetime(2026, 12, 14, 13, 0, tzinfo=TZ).timestamp()
    assert gm.parse_when("oggi", TZ, now) == int(now) == gm.parse_when("", TZ, now)
    assert datetime.fromtimestamp(gm.parse_when("domani", TZ, now), TZ).strftime("%d %H") == "15 09"
    assert datetime.fromtimestamp(gm.parse_when("+3", TZ, now), TZ).strftime("%d %H") == "17 09"
    assert datetime.fromtimestamp(gm.parse_when("2027-03-15", TZ, now), TZ).strftime("%Y-%m-%d %H") == "2027-03-15 09"
    assert datetime.fromtimestamp(gm.parse_when("2027-03-15 14:30", TZ, now), TZ).strftime("%H:%M") == "14:30"
    with pytest.raises(ValueError):
        gm.parse_when("il prossimo giovedì", TZ, now)


async def test_obiettivo_parte_solo_dopo_la_card(store):
    actions = ActionManager()
    at.configure(actions=actions)
    t, tok = turn()
    try:
        out = await gm.goal_create.ainvoke({
            "titolo": "Rimborso del volo", "risultato": "Rimborso di 230 € accreditato", "scadenza": "2027-02-28",
            "passi": [
                {"titolo": "Scrivere la richiesta", "esperto": "Pratiche", "istruzione": "Bozza di reclamo", "quando": "oggi"},
                {"titolo": "Inviarla", "esperto": "posta", "istruzione": "Manda la richiesta", "quando": "+1"},
                {"titolo": "Controllare l'accredito", "esperto": "finanze", "istruzione": "Cerca 230 €", "quando": "+20"},
            ]})
        assert "Proposta mostrata" in out and await store.list(UID) == []        # niente prima del sì
        card = t.proposals[0]["payload"]
        assert "Rimborso del volo" in card["title"] and len(card["details"]) == 3
        act, res = await actions.confirm(card["proposalId"], UID, True)
        assert act.kind == "goal.create" and res["status"] == "done" and "subito" in res["message"]
    finally:
        current_turn.reset(tok)
        at.configure(actions=None)
    g = (await store.list(UID))[0]
    assert [s["expert"] for s in g["steps"]] == ["pratiche", "comunicazioni", "finanze"]   # alias e etichette
    assert g["progress"] == 0 and g["next"]["idx"] == 0 and g["deadline"] == "2027-02-28"


async def test_piano_non_valido_e_limite_di_obiettivi(store):
    t, tok = turn()
    try:
        out = await gm.goal_create.ainvoke({"titolo": "x", "risultato": "y", "passi": [
            {"titolo": "a", "esperto": "astrologo", "istruzione": "z"},
            {"titolo": "b", "esperto": "viaggi", "istruzione": "z", "quando": "giovedì prossimo"}]})
        assert "esperto «astrologo» sconosciuto" in out and "data non valida" in out
        for i in range(gm.MAX_ACTIVE):
            await store.create(UID, f"o{i}", "r", None, [{"title": "a", "expert": "viaggi", "instruction": "i",
                                                          "due": 0}])
        out = await gm.goal_create.ainvoke({"titolo": "x", "risultato": "y", "passi": [
            {"titolo": "a", "esperto": "viaggi", "istruzione": "z"}]})
        assert "già 5 obiettivi" in out
    finally:
        current_turn.reset(tok)


# --------------------------------------------------------------------------- il motore
class Steps:
    """run_step finto: risponde secondo il passo e registra cosa riceve (anche il compito per l'esperto)."""

    def __init__(self):
        self.calls, self.plan = [], {}

    async def __call__(self, uid, g, step):
        self.calls.append((g["id"], step["idx"], step.get("expiredWait", False)))
        self.tasks = getattr(self, "tasks", []) + [gm.step_task(g, step, TZ)]
        r = self.plan.get(step["idx"], {})
        if r == "boom":
            raise RuntimeError("Groq giù")
        return {"message": f"fatto il passo {step['idx'] + 1}", **r}


async def _runner(store, steps: Steps):
    notes = []

    async def notify(uid, title, text):
        notes.append((title, text))
    return gm.GoalRunner(store, steps, notify, clock=store.clock), notes


async def _goal(store, due_offsets, deadline=None):
    now = store.clock()
    return await store.create(UID, "Vacanze di agosto", "Volo e hotel prenotati", deadline, [
        {"title": f"passo {i + 1}", "expert": "viaggi", "instruction": f"istruzione {i + 1}", "due": int(now + o)}
        for i, o in enumerate(due_offsets)])


async def test_passi_alla_loro_data_e_piano_completato(store):
    steps = Steps()
    r, notes = await _runner(store, steps)
    gid = await _goal(store, [0, 2 * 86400])
    assert await r.tick() == [gid] and steps.calls == [(gid, 0, False)]
    assert await r.tick() == []                               # il passo 2 non è ancora arrivato
    g = await store.get(UID, gid)
    assert g["progress"] == 50 and g["steps"][0]["result"] == "fatto il passo 1"
    assert any("Passo 1 fatto" in x["text"] for x in g["log"])
    # l'esperto riceve obiettivo, piano, diario e il passo da fare
    assert "Vacanze di agosto" in steps.tasks[0] and "ORA fai il passo 1" in steps.tasks[0]
    store.clock.t += 2 * 86400 + 1
    await r.tick()
    g = await store.get(UID, gid)
    assert g["status"] == "done" and g["progress"] == 100
    assert notes and "Piano completato" in notes[-1][0]


async def test_attesa_di_una_email_e_sblocco(store):
    steps = Steps()
    steps.plan[0] = {"goal_state": {"wait": {"kind": "email", "value": "rimborsi@compagnia.it",
                                             "until": int(store.clock() + 7 * 86400)}}}
    r, _ = await _runner(store, steps)
    gid = await _goal(store, [0, 0])
    await r.tick()
    g = await store.get(UID, gid)
    assert g["steps"][0]["status"] == "waiting" and g["next"]["idx"] == 0
    await r.tick()
    assert len(steps.calls) == 1                              # in attesa: il passo 2 non parte prima
    assert await r.on_email(UID, {"from": "altri@x.it", "subject": "offerte"}) == 0
    assert await r.on_email(UID, {"from": "rimborsi@compagnia.it", "subject": "Pratica 123"}) == 1
    steps.plan[0] = {}
    await r.tick()
    g = await store.get(UID, gid)
    assert g["steps"][0]["status"] == "done" and "Pratica 123" in g["steps"][0]["instruction"]


async def test_attesa_scaduta_riparte_per_sollecitare(store):
    steps = Steps()
    steps.plan[0] = {"goal_state": {"wait": {"kind": "data", "value": "", "until": int(store.clock() + 86400)}}}
    r, _ = await _runner(store, steps)
    gid = await _goal(store, [0])
    await r.tick()
    store.clock.t += 86400 + 1
    steps.plan[0] = {}
    await r.tick()
    assert steps.calls[-1] == (gid, 0, True)
    assert "attesa del passo è scaduta" in steps.tasks[-1]


async def test_obiettivo_raggiunto_prima_della_fine(store):
    steps = Steps()
    steps.plan[0] = {"goal_state": {"complete": "Rimborso arrivato: 230 €"}}
    r, notes = await _runner(store, steps)
    gid = await _goal(store, [0, 0, 0])
    await r.tick()
    g = await store.get(UID, gid)
    assert g["status"] == "done" and g["result"] == "Rimborso arrivato: 230 €"
    assert [s["status"] for s in g["steps"]] == ["done", "skipped", "skipped"]
    assert "Obiettivo raggiunto" in notes[0][0]


async def test_errori_e_pausa(store):
    steps = Steps()
    steps.plan[0] = "boom"
    r, notes = await _runner(store, steps)
    gid = await _goal(store, [0])
    await r.tick()
    g = await store.get(UID, gid)
    assert g["status"] == "active" and g["steps"][0]["failures"] == 1
    assert await r.tick() == []                               # riprova domani, non subito
    store.clock.t += 86400 + 1
    await r.tick()
    assert (await store.get(UID, gid))["status"] == "paused" and "in pausa" in notes[0][0]


async def test_massimo_tre_passi_al_giorno(store):
    steps = Steps()
    r, _ = await _runner(store, steps)
    gid = await _goal(store, [0, 0, 0, 0, 0])
    for _ in range(5):
        await r.tick()
    assert len(steps.calls) == gm.MAX_RUNS_PER_DAY
    store.clock.t += 86400
    await r.tick()
    assert len(steps.calls) == 4 and gid


async def test_scadenza_superata_avvisata_una_volta(store):
    steps = Steps()
    r, notes = await _runner(store, steps)
    await _goal(store, [30 * 86400], deadline="2020-01-01")
    await r.tick()
    await r.tick()
    assert [n[0] for n in notes] == ["🎯 Vacanze di agosto: scadenza superata"]


async def test_strumenti_dell_esperto_solo_dentro_un_passo(store):
    t, tok = turn()
    try:
        assert "Non stai lavorando" in await gm.goal_wait.ainvoke({"tipo": "email", "valore": "x@y.it"})
    finally:
        current_turn.reset(tok)
    t, tok = turn(goal={"goal_id": 1, "step_id": 42})
    try:
        assert "serve il mittente" in await gm.goal_wait.ainvoke({"tipo": "email"})
        out = await gm.goal_wait.ainvoke({"tipo": "email", "valore": "rimborsi@compagnia.it", "fino_a": "+5"})
        assert "rimborsi@compagnia.it" in out
        st = gm.take_step_state(42)
        assert st["wait"]["kind"] == "email" and st["wait"]["until"] > time.time() + 4 * 86400
        await gm.goal_complete.ainvoke({"risultato": "fatto"})
        assert gm.take_step_state(42) == {"complete": "fatto"} and gm.take_step_state(42) == {}
    finally:
        current_turn.reset(tok)


async def test_modifiche_al_piano_e_stato(store):
    gid = await _goal(store, [0, 86400])
    t, tok = turn()
    try:
        assert "aggiornato" in await gm.goal_step_edit.ainvoke({"goal_id": gid, "passo": 2, "quando": "+10",
                                                               "esperto": "finanze"})
        assert "passo 2" in await gm.goal_step_add.ainvoke({"goal_id": gid, "titolo": "Assicurazione",
                                                           "esperto": "pratiche", "istruzione": "x",
                                                           "dopo_il_passo": 1})
        assert "aggiornato" in await gm.goal_step_edit.ainvoke({"goal_id": gid, "passo": 1, "salta": True})
        g = await store.get(UID, gid)
        assert [s["title"] for s in g["steps"]] == ["passo 1", "Assicurazione", "passo 2"]
        assert g["steps"][2]["expert"] == "finanze" and g["steps"][0]["status"] == "skipped"
        assert "Vacanze di agosto" in await gm.goal_list.ainvoke({})
        assert "Diario" in await gm.goal_status.ainvoke({"goal_id": gid})
        assert "Fatto" in await gm.goal_update.ainvoke({"goal_id": gid, "azione": "pausa"})
        assert (await store.get(UID, gid))["status"] == "paused"
        assert "IN PAUSA" in gm.goal_brief(await store.get(UID, gid), TZ)
        assert "non trovato" in await gm.goal_update.ainvoke({"goal_id": 999, "azione": "chiudi"})
    finally:
        current_turn.reset(tok)
    # un altro utente non vede né tocca l'obiettivo
    assert await store.get("fam1_giulia", gid) is None
    assert not await store.set_status("fam1_giulia", gid, "cancelled")


async def test_passo_in_corso_riparte_dopo_un_riavvio(store):
    gid = await _goal(store, [0])
    step = (await store.get(UID, gid))["steps"][0]
    await store.step_finish(step["id"], "running", "")
    assert await store.due_steps(int(store.clock())) == []
    await store.setup()                                       # riavvio del server
    assert len(await store.due_steps(int(store.clock()))) == 1


# ---------------------------------------------------------------------------- passi che si ripetono
async def _repeating_goal(store, every=3, deadline=None, then_offset=None):
    now = store.clock()
    steps = [{"title": "cerca annunci", "expert": "viaggi", "instruction": "annunci auto usate", "due": int(now),
              "repeat_days": every}]
    if then_offset is not None:
        steps.append({"title": "proponi la migliore", "expert": "finanze", "instruction": "scegli",
                      "due": int(now + then_offset)})
    return await store.create(UID, "Auto per marzo", "Auto scelta", deadline, steps)


async def test_passo_si_ripete_con_la_storia_e_senza_doppioni(store):
    steps = Steps()
    r, _ = await _runner(store, steps)
    gid = await _repeating_goal(store, every=3)
    assert await r.tick() == [gid]
    g = await store.get(UID, gid)
    s = g["steps"][0]
    assert s["status"] == "todo" and s["repeatDays"] == 3 and "fatto il passo 1" in s["history"]
    assert any("Lo rifaccio il" in x["text"] for x in g["log"])
    assert await r.tick() == []                                  # non prima di 3 giorni
    store.clock.t += 3 * 86400 + 60
    assert await r.tick() == [gid]
    # la seconda volta l'esperto sa cosa ha già trovato e che deve segnalare solo le novità
    assert "si RIPETE ogni 3 giorni" in steps.tasks[1] and "Già trovato" in steps.tasks[1]
    assert "fatto il passo 1" in steps.tasks[1]


async def test_ripetizione_si_ferma_alla_scadenza_o_al_passo_dopo(store):
    now = store.clock()
    g = {"deadline": datetime.fromtimestamp(now + 2 * 86400, TZ).strftime("%Y-%m-%d"),
         "steps": [{"idx": 0, "status": "running", "due": int(now)}]}
    step = {"idx": 0, "repeatDays": 3}
    assert gm.next_repeat(g, step, int(now), TZ) is None                 # oltre la scadenza
    g2 = {"deadline": None, "steps": [{"idx": 0, "status": "running", "due": int(now)},
                                       {"idx": 1, "status": "todo", "due": int(now + 86400)}]}
    assert gm.next_repeat(g2, step, int(now), TZ) is None                # il passo dopo arriva prima
    g3 = {"deadline": None, "steps": [{"idx": 0, "status": "running", "due": int(now)}]}
    assert gm.next_repeat(g3, step, int(now), TZ) == int(now) + 3 * 86400
    assert gm.next_repeat(g3, {"idx": 0, "repeatDays": None}, int(now), TZ) is None


async def test_niente_di_nuovo_resta_nel_diario(store):
    steps = Steps()
    steps.plan[0] = {"message": "Niente di nuovo rispetto all'ultima volta."}
    r, _ = await _runner(store, steps)
    gid = await _repeating_goal(store, every=2)
    await r.tick()
    g = await store.get(UID, gid)
    assert any("(niente di nuovo)" in x["text"] for x in g["log"])
    assert gm.NOTHING_NEW.match("Niente di nuovo.") and not gm.NOTHING_NEW.match("Nuovo annuncio: niente di nuovo")


async def test_ogni_giorni_dagli_strumenti(store):
    t, tok = turn("ricontrolla gli annunci ogni 3 giorni")
    try:
        gid = await _repeating_goal(store, every=None)
        out = await gm.goal_step_edit.ainvoke({"goal_id": gid, "passo": 1, "ogni_giorni": 3})
        assert out == "Passo aggiornato."
        assert (await store.get(UID, gid))["steps"][0]["repeatDays"] == 3
        await gm.goal_step_edit.ainvoke({"goal_id": gid, "passo": 1, "ogni_giorni": 0})
        assert not (await store.get(UID, gid))["steps"][0]["repeatDays"]
    finally:
        current_turn.reset(tok)


async def test_vecchio_database_riceve_le_colonne_nuove():
    db = await aiosqlite.connect(":memory:")
    try:
        await db.executescript(gm.SCHEMA)          # tabelle «vecchie», senza repeat_days e history
        await db.execute("ALTER TABLE goal_steps RENAME TO old")
        await db.execute("CREATE TABLE goal_steps (id INTEGER PRIMARY KEY AUTOINCREMENT, goal_id INTEGER NOT NULL, "
                         "idx INTEGER NOT NULL, title TEXT NOT NULL, expert TEXT NOT NULL, instruction TEXT NOT NULL, "
                         "due INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'todo', wait_kind TEXT, wait_value TEXT, "
                         "wait_until INTEGER, failures INTEGER NOT NULL DEFAULT 0, result TEXT, done INTEGER)")
        s = gm.GoalStore(db)
        await s.setup()
        cur = await db.execute("PRAGMA table_info(goal_steps)")
        assert {"repeat_days", "history"} <= {r[1] for r in await cur.fetchall()}
    finally:
        await db.close()


def test_esperti_degli_obiettivi_hanno_la_ricerca_web():
    import os
    from pathlib import Path

    from alfred_agents.skills import SkillRegistry
    from alfred_agents.tools import build_tools
    os.environ.setdefault("GROQ_API_KEY", "gsk_test_finta")
    reg = SkillRegistry(Path(__file__).resolve().parents[1] / "skills")
    tools = build_tools(reg, None)
    for name in [x.strip() for x in gm.WEB_EXPERTS.split(",")]:
        assert "web_search" in {t.name for t in tools[name]}, name
