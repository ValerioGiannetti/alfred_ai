"""Sicurezza in Alfred (security.py): eventi della Sentinella, allarmi con «Sono io / Non sono io», conosciuti,
battito, container, riassunti, tool ed endpoint."""
from __future__ import annotations

import pytest

from alfred_agents import security as sec
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn

ADMIN = "fam_valerio"


class Clock:
    def __init__(self):
        self.t = 1_766_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
async def S(tmp_path):
    st = await Store(str(tmp_path / "a.db")).open()
    clock = Clock()
    s = sec.Security(st.db, clock=clock)
    await s.setup()
    s.admins = {ADMIN}
    s.sent = []

    async def notify(uid, title, text, suggestion=None):
        s.sent.append((uid, title, text, suggestion))
    s.notify = notify
    s.test_clock = clock
    yield s
    sec.configure(None)
    await st.close()


def login(ip="6.6.6.6", key="SHA256:abc", user="root"):
    return {"kind": "ssh_login", "user": user, "ip": ip, "method": "publickey", "key": key, "keytype": "ED25519"}


async def test_primo_battito_e_fotografia(S):
    await S.ingest({"host": "vps", "events": [{"kind": "baseline", "files": 30, "users": 25, "ports": 6}]})
    assert [t for _, t, _, _ in S.sent] == ["🛡️ Sentinella attiva"]
    await S.ingest({"host": "vps", "events": []})                   # battito normale: silenzio
    assert len(S.sent) == 1


async def test_allarme_sono_io_e_poi_silenzio(S):
    await S.ingest({"host": "vps", "events": []})
    S.sent.clear()
    ids = await S.ingest({"host": "vps", "events": [login(), {"kind": "sudo", "user": "root", "as": "root",
                                                               "cmd": "/bin/bash", "tty": "pts/0"}]})
    assert len(ids) == 2
    uid, title, text, sug = S.sent[-1]
    assert uid == ADMIN and title == "⚠️ Sicurezza: 2 eventi" and "6.6.6.6" in text and "SHA256:abc" in text
    assert sug["acceptLabel"] == "Sono io" and sug["declineLabel"] == "Non sono io"
    assert f"n° {ids[0]}, {ids[1]}" in sug["accept"] and "Non sono stato io" in sug["decline"]
    marked = await S.mine(ids)
    assert len(marked) == 2
    assert await S.known("key", "SHA256:abc") and await S.known("sudo", "root")
    S.sent.clear()
    again = await S.ingest({"host": "vps", "events": [login(ip="7.7.7.7"), {"kind": "sudo", "user": "root",
                                                                            "as": "root", "cmd": "ls", "tty": "x"}]})
    assert again == [] and S.sent == []                             # stessa chiave, altro IP: è sempre lui
    assert len((await S.summary())["logins"]) == 2


async def test_accesso_con_password_e_ip_conosciuto(S):
    await S.add_known("ip", "100.64.0.5")
    assert await S.ingest({"events": [login(ip="100.64.0.5", key="")]}) == []
    assert len(await S.ingest({"events": [login(ip="8.8.8.8", key="")]})) == 1
    ev = (await S.recent(alerts_only=True))[0]
    await S.mine([ev["id"]])
    assert await S.known("ip", "8.8.8.8")                           # senza chiave si ricorda l'IP


async def test_non_sono_io_da_la_lista(S):
    ids = await S.ingest({"events": [login(), {"kind": "file_changed", "path": "/root/.ssh/authorized_keys",
                                               "change": "modificato", "keys_added": [{"fp": "SHA256:zz", "comment": "x"}],
                                               "secret": False}, {"kind": "root_account", "user": "toor"}]})
    _, steps = await S.not_mine(ids)
    assert {e["status"] for e in await S.get(ids)} == {"notmine"}
    text = "\n".join(steps)
    assert "authorized_keys" in text and "UID 0" in text and "snapshot" in text
    assert not await S.known("key", "SHA256:abc")


async def test_altri_eventi_e_porte(S):
    ids = await S.ingest({"events": [{"kind": "port_new", "port": "tcp 0.0.0.0:4444"},
                                     {"kind": "user_added", "user": "b", "uid": 1001, "shell": "/bin/sh"},
                                     {"kind": "rkhunter", "warnings": ["Warning: x"]},
                                     {"kind": "sconosciuto"}, "spazzatura"]})
    assert len(ids) == 3
    await S.mine(ids[:1])
    assert await S.ingest({"events": [{"kind": "port_new", "port": "tcp 0.0.0.0:4444"}]}) == []
    secret = await S.ingest({"events": [{"kind": "file_changed", "path": "/etc/shadow", "change": "modificato",
                                         "secret": True}]})
    assert "non mostrato" in (await S.get(secret))[0]["detail"]["note"]


async def test_tentativi_contati_non_allarmi(S):
    await S.ingest({"events": [], "stats": {"ssh_fail": 120, "fail_ips": {"1.1.1.1": 100, "2.2.2.2": 20}}})
    await S.ingest({"events": [], "stats": {"ssh_fail": 30, "fail_ips": {"1.1.1.1": 30}}})
    s = await S.summary()
    assert s["ssh_fail_today"] == 150 and s["alerts"] == []
    line = await S.briefing(ADMIN)
    assert "150 tentativi respinti" in line and "nessun allarme aperto" in line and "sentinella attiva" in line
    assert await S.briefing("altro") is None


async def test_la_sentinella_tace(S):
    await S.tick()
    assert S.sent == []                                             # mai collegata: niente allarmi
    await S.ingest({"host": "vps", "events": []})
    S.sent.clear()
    S.test_clock.t += sec.SILENT_S + 60
    await S.tick()
    assert "tace" in S.sent[-1][1]
    await S.tick()
    assert len(S.sent) == 1                                         # una volta sola
    assert "zitta" in (await S.summary())["sentinel"]
    await S.ingest({"host": "vps", "events": []})
    assert S.sent[-1][1] == "✓ Sentinella di nuovo attiva"


class FakeDocker:
    enabled = True

    def __init__(self):
        self.cs = [{"id": "a1", "name": "alfred_backend", "image": "alfred-backend:latest"},
                   {"id": "b1", "name": "docker-proxy", "image": "lscr.io/linuxserver/socket-proxy:latest"}]
        self.hc = {"b1": {"Binds": ["/var/run/docker.sock:/var/run/docker.sock:ro"]}}

    async def containers(self):
        return self.cs

    async def inspect(self, cid):
        return {"HostConfig": self.hc.get(cid, {})}


async def test_container(S):
    S.docker = FakeDocker()
    await S.check_containers()
    assert S.sent == [] and await S.known("image", "alfred-backend")     # prima fotografia
    S.docker.cs.append({"id": "c1", "name": "alfred_backend-2", "image": "alfred-backend:latest"})
    S.docker.cs.append({"id": "d1", "name": "xmrig", "image": "evil/xmrig:latest"})
    S.docker.cs.append({"id": "e1", "name": "debug", "image": "alfred-backend:latest"})
    S.docker.hc["e1"] = {"Privileged": True}
    await S.check_containers()
    text = S.sent[-1][2]
    assert "xmrig" in text and "debug" in text and "privilegiato" in text and "alfred_backend-2" not in text
    await S.check_containers()
    assert len(S.sent) == 1                                          # già visti
    ev = [e for e in await S.recent(alerts_only=True) if "xmrig" in e["title"]]
    await S.mine([ev[0]["id"]])
    assert await S.known("image", "evil/xmrig")


async def test_tool(S):
    sec.configure(S)
    tok = current_turn.set(Turn(user_id=ADMIN, tz="Europe/Rome", user_text="x"))
    try:
        ids = await S.ingest({"events": [login()]})
        out = await sec.sicurezza_stato.ainvoke({})
        assert "SENZA RISPOSTA" in out and f"n° {ids[0]}" in out
        assert "Segnati come tuoi" in await sec.sicurezza_sono_io.ainvoke({"numeri": ids})
        assert "eri tu" in await sec.sicurezza_stato.ainvoke({})
        assert "key: SHA256:abc" in await sec.sicurezza_conosciuti.ainvoke({})
        assert "Tolto" in await sec.sicurezza_dimentica.ainvoke({"tipo": "key", "valore": "SHA256:abc"})
        ids2 = await S.ingest({"events": [login()]})
        out = await sec.sicurezza_non_sono_io.ainvoke({"numeri": ids2})
        assert "Possibile intrusione" in out and "1." in out
        assert "Nessun allarme" in await sec.sicurezza_sono_io.ainvoke({"numeri": [9999]})
    finally:
        current_turn.reset(tok)
    tok = current_turn.set(Turn(user_id="fam_figlio", tz="Europe/Rome", user_text="x"))
    try:
        assert "riservata" in await sec.sicurezza_stato.ainvoke({})
    finally:
        current_turn.reset(tok)


def test_routing_e_tool_di_devops():
    from pathlib import Path

    from alfred_agents.routing_cues import CUES
    from alfred_agents.skills import SkillRegistry
    from alfred_agents.tools import build_tools
    for s in ("Sono stato io: eventi di sicurezza n° 3, 4", "Non sono stato io: eventi di sicurezza n° 5. Cosa devo fare?",
              "qualcuno è entrato nel server?", "com'è la sicurezza del server?"):
        assert CUES["devops"].search(s.lower()), s
    reg = SkillRegistry(Path(__file__).resolve().parents[1] / "skills")
    names = {t.name for t in build_tools(reg, None)["devops"]}
    assert {"sicurezza_stato", "sicurezza_sono_io", "sicurezza_non_sono_io"} <= names


async def test_endpoint(S):
    """Senza token configurato l'endpoint non esiste; token sbagliato → 401; giusto → eventi registrati."""
    tok = "x" * 40
    assert (await sec.handle_events(S, "", "Bearer " + tok, b"{}"))[0] == 404
    assert (await sec.handle_events(S, "corto", "Bearer corto", b"{}"))[0] == 404
    assert (await sec.handle_events(None, tok, "Bearer " + tok, b"{}"))[0] == 404
    assert (await sec.handle_events(S, tok, "Bearer sbagliato", b"{}"))[0] == 401
    assert (await sec.handle_events(S, tok, None, b"{}"))[0] == 401
    assert (await sec.handle_events(S, tok, "Bearer " + tok, b"non json"))[0] == 400
    assert (await sec.handle_events(S, tok, "Bearer " + tok, b'{"events": "x"}'))[0] == 400
    assert (await sec.handle_events(S, tok, "Bearer " + tok, b"x" * 2_000_001))[0] == 413
    import json
    st, body = await sec.handle_events(S, tok, "Bearer " + tok, json.dumps({"host": "vps", "events": [login()]}).encode())
    assert st == 200 and body == {"ok": True, "alerts": 1}
