"""Fili aperti («Riprendi»): archivio, scrittura della nota quando l'argomento cambia, privacy della posta, tool,
contesto, briefing e messaggi dell'app."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from alfred_agents import threads as th
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn

UID = "fam_valerio"


class Clock:
    def __init__(self, t=1_766_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
async def store(tmp_path):
    s = await Store(str(tmp_path / "a.db")).open()
    clock = Clock()
    ts = th.ThreadStore(s.db, clock=clock)
    await ts.setup()
    ts.test_clock = clock
    yield ts
    th.configure(None)
    await s.close()


def res(expert, msg):
    return [{"name": expert, "message": msg, "id": "m1"}]


async def test_archivio_aggiorna_chiude_scade(store):
    a = await store.add(UID, "Studio reti neurali", "Spiegata la backpropagation, mancano gli esercizi 3-5", "studio")
    b = await store.add(UID, "Idea consulenza", "Fatti i conti", "boh")
    assert [t["id"] for t in await store.open(UID)] == [b, a]          # il più recente prima
    assert (await store.open(UID))[0]["area"] == "altro"                 # area sconosciuta → altro
    assert await store.open("altro") == []
    assert not await store.close("altro", a)
    assert await store.update(UID, a, None, "Fatti gli esercizi 3 e 4, manca il 5")
    assert not await store.close(UID, a, "boh")
    assert await store.close(UID, b, "dismissed")
    assert [t["note"] for t in await store.open(UID)] == ["Fatti gli esercizi 3 e 4, manca il 5"]
    store.test_clock.t += (th.KEEP_DAYS + 1) * 86400
    assert await store.expire() == 1 and await store.open(UID) == []


async def test_tracker_scrive_al_cambio_di_argomento(store):
    calls, changes = [], []

    async def write(msgs):
        calls.append(msgs[1].content)
        return th.ThreadNote(open=True, title="Studio reti neurali", note="Mancano gli esercizi 3-5", area="studio")

    async def on_change(uid):
        changes.append(uid)

    tr = th.ThreadTracker(store, write, on_change, clock=store.test_clock)
    await tr.add(UID, "spiegami la backpropagation", res("istruzione", "La backpropagation…"))
    await tr.add(UID, "e il gradiente?", res("istruzione", "Il gradiente…"))
    assert calls == []                                  # stesso argomento: si aspetta
    await tr.add(UID, "che tempo fa domani?", res("concierge", "Sole"))
    assert len(calls) == 1 and "backpropagation" in calls[0] and "che tempo" not in calls[0]
    assert changes == [UID]
    [t] = await store.open(UID)
    assert t["title"] == "Studio reti neurali" and t["area"] == "studio"
    assert len(tr.pending[UID]) == 1                    # il meteo resta in sospeso


async def test_tracker_aggiorna_chiude_e_ignora_domande_secche(store):
    a = await store.add(UID, "Studio reti neurali", "Mancano gli esercizi 3-5", "studio")
    b = await store.add(UID, "Auto per marzo", "Da scegliere tra 3 modelli", "obiettivo")
    notes = iter([
        th.ThreadNote(open=True, same_as=a, title="", note="Fatto il 3, mancano 4 e 5", closes=[b, 999]),
        th.ThreadNote(open=False),
    ])
    seen = []

    async def write(msgs):
        seen.append(msgs[1].content)
        return next(notes)

    tr = th.ThreadTracker(store, write, clock=store.test_clock)
    await tr.add(UID, "facciamo l'esercizio 3", res("istruzione", "Ecco"))
    assert await tr.flush(UID) == a
    assert f"n° {a}" in seen[0] and f"n° {b}" in seen[0]   # il modello vede i fili già aperti
    [t] = await store.open(UID)
    assert t["id"] == a and t["note"] == "Fatto il 3, mancano 4 e 5" and t["title"] == "Studio reti neurali"
    await tr.add(UID, "che ore sono?", res("alfred", "Le 10"))
    assert await tr.flush(UID) is None and len(await store.open(UID)) == 1
    assert await tr.flush(UID) is None                    # niente in sospeso: niente modello
    assert len(seen) == 2


async def test_silenzio_e_troppi_turni(store):
    n = []

    async def write(msgs):
        n.append(1)
        return th.ThreadNote(open=False)

    tr = th.ThreadTracker(store, write, clock=store.test_clock, idle_s=60)
    await tr.add(UID, "ciao", res("alfred", "Ciao"))
    await tr.tick()
    assert n == []
    store.test_clock.t += 61
    await tr.tick()
    assert n == [1] and UID not in tr.pending
    for i in range(th.MAX_PENDING):
        await tr.add(UID, f"domanda {i}", res("alfred", "ok"))
    assert n == [1, 1]


async def test_posta_mai_al_modello_delle_note(store):
    seen = []

    async def write(msgs):
        seen.append(msgs[1].content)
        return th.ThreadNote(open=False)

    tr = th.ThreadTracker(store, write, clock=store.test_clock)
    await tr.add(UID, "leggimi la mail di Mario sul contratto segreto",
                 res("comunicazioni", "Mario scrive: il codice è 1234"))
    await tr.flush(UID)
    assert "Mario" not in seen[0] and "1234" not in seen[0] and "posta controllata" in seen[0]


async def test_errore_del_modello_non_disturba(store):
    async def write(msgs):
        raise RuntimeError("giù")

    tr = th.ThreadTracker(store, write, clock=store.test_clock)
    await tr.add(UID, "spiegami X", res("istruzione", "X è…"))
    assert await tr.flush(UID) is None and await store.open(UID) == []


async def test_tool(store):
    changes = []

    async def on_change(uid):
        changes.append(uid)

    th.configure(store, on_change)
    tok = current_turn.set(Turn(user_id=UID, tz="Europe/Rome", user_text="segna qui"))
    try:
        assert "Nessun" in await th.fili_aperti.ainvoke({})
        out = await th.segna_qui.ainvoke({"titolo": "Business consulenza", "nota": "Mancano i concorrenti",
                                          "area": "business"})
        assert "Riprendi" in out and changes == [UID]
        [t] = await store.open(UID)
        listing = await th.fili_aperti.ainvoke({})
        assert f"n° {t['id']}" in listing and "Mancano i concorrenti" in listing
        assert "chiuso" in await th.chiudi_filo.ainvoke({"numero": t["id"], "motivo": "non serve"})
        assert "Nessun filo" in await th.chiudi_filo.ainvoke({"numero": t["id"]})
        assert await store.open(UID) == [] and changes == [UID, UID]
    finally:
        current_turn.reset(tok)


def test_testi_contesto_e_briefing():
    now = 1_766_000_000_000
    ts = [{"id": i, "title": f"T{i}", "note": f"nota {i}", "area": "studio", "updated": now - i * 86400_000}
          for i in range(1, 5)]
    ctx = th.context_text(ts, now)
    assert "Fili aperti" in ctx and "T3" in ctx and "T4" not in ctx and "ieri" in ctx
    assert th.context_text([], now) == ""
    assert th.briefing_line(ts, now).startswith("Lasciato a metà: T1 (ieri)")
    assert th.briefing_line([], now) is None
    assert th.ago(now - 5 * 3600_000, now) == "5 ore fa" and th.ago(now, now) == "poco fa"


async def test_messaggi_dell_app(store):
    from alfred_agents.service import AlfredService
    out, sent = [], []

    async def send(env):
        out.append(env)

    async def broadcast(uid, env):
        sent.append(env)

    a = await store.add(UID, "Studio", "nota", "studio")
    svc = SimpleNamespace(threads=store, hub=SimpleNamespace(broadcast=broadcast))
    svc.push_threads = lambda uid: AlfredService.push_threads(svc, uid)
    conn = SimpleNamespace(user=SimpleNamespace(id=UID), send=send)
    await AlfredService.on_threads(svc, conn, {"type": "threads.request", "payload": {}})
    assert out[-1]["type"] == "threads.list" and out[-1]["payload"]["threads"][0]["title"] == "Studio"
    await AlfredService.on_threads(svc, conn, {"type": "threads.update", "payload": {"id": "x"}})
    assert out[-1]["payload"]["code"] == "bad_request"
    await AlfredService.on_threads(svc, conn, {"type": "threads.update", "payload": {"id": a, "op": "dismiss"}})
    assert sent[-1]["payload"]["threads"] == [] and await store.open(UID) == []


def test_alfred_ha_i_tool_e_le_frasi():
    from pathlib import Path

    from alfred_agents.routing_cues import ALFRED_OWN
    from alfred_agents.skills import SkillRegistry
    from alfred_agents.tools import build_tools
    reg = SkillRegistry(Path(__file__).resolve().parents[1] / "skills")
    names = [t.name for t in build_tools(reg, None)[reg.orchestrator_name]]
    assert {"fili_aperti", "segna_qui", "chiudi_filo"} <= set(names)
    for s in ("dove eravamo rimasti?", "segna qui", "ricordami dove sono arrivato", "cosa avevo lasciato a metà?"):
        assert ALFRED_OWN.search(s), s
    assert not ALFRED_OWN.search("riprendiamo lo studio delle reti neurali")
