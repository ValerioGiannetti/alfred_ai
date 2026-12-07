"""Abitudini di posta: history.list simulato, nessuna chiamata a Google."""
from __future__ import annotations

import httpx
import pytest

from alfred_agents.mail_habits import MailHabits, SenderStats, unsubscribe_targets
from alfred_agents.store import Store

NOW = 1_764_000_000.0      # secondi


class FakeAuth:
    def __init__(self):
        self.history: list[dict] = []
        self.messages: dict[str, dict] = {}
        self.calls = []

    async def request(self, uid, method, url, params=None, **kw):
        path = url.split("/users/me", 1)[1]
        self.calls.append(path)
        if path == "/profile":
            return httpx.Response(200, json={"historyId": "100"})
        if path == "/messages":
            return httpx.Response(200, json={"messages": [{"id": i} for i in self.messages if i.startswith("old")]})
        if path.startswith("/messages/"):
            return httpx.Response(200, json=self.messages[path.split("/")[-1]])
        if path == "/history":
            h, self.history = self.history, []
            return httpx.Response(200, json={"history": h, "historyId": "200"})
        raise AssertionError(path)


class FakeGoogle:
    enabled = True

    def __init__(self):
        self.auth = FakeAuth()


def msg(sender, unread=True, labels=("INBOX",), ts=NOW, unsub=None):
    headers = [{"name": "From", "value": f"{sender.split('@')[0].title()} <{sender}>"},
               {"name": "Subject", "value": "ciao"}]
    if unsub:
        headers += [{"name": "List-Unsubscribe", "value": unsub},
                    {"name": "List-Unsubscribe-Post", "value": "List-Unsubscribe=One-Click"}]
    return {"labelIds": list(labels) + (["UNREAD"] if unread else []), "internalDate": str(int(ts * 1000)),
            "payload": {"headers": headers}}


@pytest.fixture
async def env(tmp_path):
    store = await Store(str(tmp_path / "m.db")).open()
    g = FakeGoogle()
    h = MailHabits(store.db, g, clock=lambda: NOW)
    await h.setup()
    yield h, g
    await store.close()


async def test_impara_chi_leggi_e_chi_ignori(env):
    h, g = env
    # punto di partenza: 2 email vecchie già lette dalla banca
    g.auth.messages = {"old1": msg("avvisi@banca.it", unread=False), "old2": msg("avvisi@banca.it", unread=False)}
    assert (await h.sync("u"))["new"] == 2
    # nuove email: 2 dalla banca (lette in fretta), 5 newsletter cestinate senza aprirle
    for i in range(2):
        g.auth.messages[f"b{i}"] = msg("avvisi@banca.it")
    for i in range(5):
        g.auth.messages[f"n{i}"] = msg("promo@negozio.com", unsub="<https://negozio.com/u?x=1>, <mailto:u@negozio.com>")
    added = [{"messagesAdded": [{"message": {"id": k, "labelIds": ["INBOX", "UNREAD"]}}]}
             for k in g.auth.messages if not k.startswith("old")]
    reads = [{"labelsRemoved": [{"message": {"id": f"b{i}", "labelIds": ["INBOX"]}, "labelIds": ["UNREAD"]}]}
             for i in range(2)]
    trash = [{"labelsAdded": [{"message": {"id": f"n{i}", "labelIds": ["TRASH"]}, "labelIds": ["TRASH"]}]}
             for i in range(5)]
    g.auth.history = added + reads + trash
    res = await h.sync("u")
    # arrivate e lette/cestinate nello stesso quarto d'ora: contano lo stesso
    assert res == {"new": 7, "read": 2, "dropped": 5}
    kinds = await h.kinds("u")
    assert kinds["avvisi@banca.it"] == "importante" and kinds["promo@negozio.com"] == "ignorato"
    promo = await h.sender("u", "PROMO@negozio.com")
    assert promo.unsub_post and promo.dropped == 5 and promo.read == 0


def test_bersagli_disiscrizione():
    assert unsubscribe_targets("<https://x.it/u>, <mailto:a@x.it?subject=stop>") == ("https://x.it/u", "a@x.it?subject=stop")
    assert unsubscribe_targets(None) == (None, None)
    s = SenderStats("a@b.it", "A", received=2, read=2, read_fast=2, dropped=0, unsub=None, unsub_post=False)
    assert s.kind == "normale"          # troppo poche email per giudicare
