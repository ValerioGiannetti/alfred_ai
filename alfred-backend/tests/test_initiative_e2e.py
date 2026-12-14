"""Iniziativa autorizzata, percorso completo con il protocollo dell'app (fixture di test_delegate)."""
from __future__ import annotations

from tests.test_delegate import TOKEN, env  # noqa: F401


def test_iniziativa_autorizzata_arriva_in_chat(env):
    """proactive.act: Alfred lavora in background e scrive «Ho preso l'iniziativa…» in chat."""
    client, brain, holder = env
    svc = holder["svc"]
    with client.websocket_connect("/ws/agent", headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        res = client.portal.call(svc.run_initiative, "fam1_marco", "Pioggia e allenamento",
                                 "Metti nella scheda di oggi un circuito al chiuso")
        got = None
        for _ in range(30):
            f = ws.receive_json()
            if f["type"] == "chat.reply":
                got = f["payload"]
                break
    assert got and got["text"].startswith("**Ho preso l'iniziativa: Pioggia e allenamento**")
    assert res["reply"] and "iniziativa" not in res["reply"]
