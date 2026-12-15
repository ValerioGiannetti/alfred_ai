"""Abbonamenti e bollette (subscriptions.py): ricevute → spese ricorrenti, costo al mese, rinnovi e avvisi."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import aiosqlite

from alfred_agents import subscriptions as sb
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn


def test_cadenza_e_costo_al_mese():
    d = date
    assert sb.cadence_of([d(2026, 1, 5), d(2026, 2, 5), d(2026, 3, 6), d(2026, 4, 5)]) == (30, "mensile")
    assert sb.cadence_of([d(2025, 3, 1), d(2026, 3, 2)]) == (365, "annuale")
    assert sb.cadence_of([d(2026, 1, 1), d(2026, 3, 2), d(2026, 5, 1)]) == (61, "bimestrale")
    assert sb.cadence_of([d(2026, 1, 1)]) is None                          # un solo pagamento: non ricorrente
    assert sb.monthly_cost(120.0, 365) == 10.0 and sb.monthly_cost(13.99, 30) == 13.99 and sb.monthly_cost(80, 61) == 40.0


def test_raggruppa_le_ricevute():
    r = lambda s, k, a, dd: {"service": s, "kind": k, "amount": a, "date": dd, "sender": ""}
    found = [r("Netflix", "abbonamento", 13.99, date(2026, 9, 3)), r("netflix", "abbonamento", 13.99, date(2026, 10, 3)),
             r("Netflix", "abbonamento", 13.99, date(2026, 11, 3)), r("Enel Energia", "bolletta", 80.0, date(2026, 7, 1)),
             r("Enel Energia", "bolletta", 95.0, date(2026, 9, 1)), r("Amazon", "abbonamento", 49.9, date(2026, 6, 1))]
    out = {g["key"]: g for g in sb.group_receipts(found)}
    assert out["netflix"]["cadence"] == "mensile" and out["netflix"]["next_date"] == "2026-12-03"
    assert out["enel energia"]["kind"] == "bolletta" and out["enel energia"]["amount"] == 95.0
    assert "amazon" not in out                                              # una sola volta


class FakeExtractor:
    async def ainvoke(self, msgs):
        return sb.ReceiptBatch(items=[sb.Receipt(n=i, service="Spotify", amount=10.99, kind="abbonamento")
                                      for i in range(3)] + [sb.Receipt(n=3, service="Promo", kind="altro")])


class FakeGmail:
    def __init__(self):
        self.queries = []

    async def search(self, uid, q, max_results=10):
        self.queries.append(q)
        dates = ["Tue, 01 Sep 2026 10:00:00 +0200", "Thu, 01 Oct 2026 10:00:00 +0200",
                 "Sun, 01 Nov 2026 10:00:00 +0200", "Sun, 01 Nov 2026 10:00:00 +0200"]
        return [{"from": "Spotify <no-reply@spotify.com>", "subject": "La tua ricevuta", "snippet": "10,99 €",
                 "date": d} for d in dates]


async def test_lettura_solo_se_accesa_e_avviso_di_rinnovo(tmp_path):
    store = await Store(str(tmp_path / "a.db")).open()
    gmail = FakeGmail()
    pushes, msgs = [], []

    async def push(uid, title, body, **kw):
        pushes.append(body)
        return True

    async def broadcast(uid, env):
        msgs.append(env["payload"])
    svc = SimpleNamespace(push=push, hub=SimpleNamespace(broadcast=broadcast), s=SimpleNamespace(timezone="Europe/Rome"))
    subs = sb.Subscriptions(store.db, store, google=SimpleNamespace(enabled=True, gmail=gmail),
                            extractor=FakeExtractor(), svc=svc)
    await subs.setup()
    sb.configure(subs)
    tok = current_turn.set(Turn(user_id="fam_v", profile={}, user_text="quanto spendo in abbonamenti?"))
    try:
        assert (await subs.scan("fam_v"))["mails"] == 0 and gmail.queries == []      # spenta: niente email
        assert "SPENTA" in await sb.abbonamenti.ainvoke({})
        out = await sb.lettura_ricevute.ainvoke({"attiva": True})
        assert "4 email" in out and "1 spese ricorrenti" in out
        lst = await sb.abbonamenti.ainvoke({})
        assert "Spotify" in lst and "mensile" in lst
        # avviso 7 giorni prima del rinnovo, una volta sola
        row = (await subs.list("fam_v"))[0]
        nd = date.fromisoformat(row["next_date"])
        from datetime import timedelta
        assert await subs.alert("fam_v", nd - timedelta(days=5)) == 1
        assert await subs.alert("fam_v", nd - timedelta(days=4)) == 0
        assert "Spotify" in pushes[0] and msgs[0]["suggestion"]["accept"] == "Aiutami a disdire Spotify"
        assert "da disdire" in await sb.segna_abbonamento.ainvoke({"servizio": "spotify", "stato": "da_disdire"})
        await sb.segna_abbonamento.ainvoke({"servizio": "spotify", "stato": "ignorato"})
        assert await subs.list("fam_v") == []
    finally:
        current_turn.reset(tok)
        sb.configure(None)
        await store.close()
