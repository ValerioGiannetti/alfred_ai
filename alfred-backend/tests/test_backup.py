"""Backup cifrati con copia su Drive e prova di ripristino (backup.py) e riparazioni automatiche di DevOps."""
from __future__ import annotations

import io
import json
import sqlite3
import tarfile
import time
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

from alfred_agents import backup as bk
from alfred_agents.devops import DevOps, Docker

KEY = "una frase lunga di prova per la chiave dei backup"


# --------------------------------------------------------------------------- cifratura
def _enc(data: bytes, key: str = KEY) -> bytes:
    out = io.BytesIO()
    w = bk.EncryptWriter(out, key)
    w.write(data)
    w.close()
    return out.getvalue()


def _dec(blob: bytes, key: str = KEY) -> bytes:
    out = io.BytesIO()
    bk.decrypt(io.BytesIO(blob), out, key)
    return out.getvalue()


def test_cifratura_andata_e_ritorno():
    data = b"alfred " * 400_000                     # più blocchi da 1 MB
    blob = _enc(data)
    assert blob.startswith(bk.MAGIC) and data[:100] not in blob
    assert _dec(blob) == data
    assert _dec(_enc(b"")) == b""


def test_chiave_sbagliata_file_troncato_o_modificato():
    blob = _enc(b"x" * 3_000_000)
    with pytest.raises(ValueError, match="chiave sbagliata"):
        _dec(blob, "altra chiave")
    with pytest.raises(ValueError, match="troncato"):
        _dec(blob[:-500])
    # togliere l'ultimo blocco intero: il penultimo non ha il segno "ultimo"
    first_len = int.from_bytes(blob[len(bk.MAGIC) + 16:len(bk.MAGIC) + 20], "big")
    cut = len(bk.MAGIC) + 16 + 4 + 12 + first_len
    with pytest.raises(ValueError, match="troncato"):
        _dec(blob[:cut])
    bad = bytearray(blob)
    bad[200] ^= 1
    with pytest.raises(ValueError):
        _dec(bytes(bad))


# --------------------------------------------------------------------------- quali tenere
def test_sette_giornalieri_e_quattro_settimanali():
    start = datetime(2026, 12, 13, 3, 30)
    names = [f"alfred-{(start - timedelta(days=i)):%Y%m%d-%H%M%S}.tar.gz.enc" for i in range(60)]
    names.append(f"alfred-{start.replace(hour=15):%Y%m%d-%H%M%S}.tar.gz.enc")     # secondo dello stesso giorno
    keep = bk.to_keep(names)
    days = sorted({bk.stamp_of(n).date() for n in keep}, reverse=True)
    assert len(keep) == 11
    assert days[:7] == [start.date() - timedelta(days=i) for i in range(7)]
    assert f"alfred-{start.replace(hour=15):%Y%m%d-%H%M%S}.tar.gz.enc" in keep       # il più recente del giorno
    weeks = {tuple(d.isocalendar()[:2]) for d in days[7:]}
    assert len(weeks) == 4


# --------------------------------------------------------------------------- backup completo
class FakeDrive:
    def __init__(self):
        self.files: dict[str, dict] = {}
        self.n = 0

    async def folder(self, uid, name):
        return "cartella"

    async def upload(self, uid, path, folder):
        self.n += 1
        self.files[str(self.n)] = {"id": str(self.n), "name": Path(path).name, "data": Path(path).read_bytes()}
        return {"id": str(self.n)}

    async def list(self, uid, folder):
        return [{"id": f["id"], "name": f["name"]} for f in self.files.values()]

    async def delete(self, uid, fid):
        self.files.pop(fid)


def _qdrant():
    snaps = {}

    def handler(req: httpx.Request):
        p = req.url.path
        if p == "/collections":
            return httpx.Response(200, json={"result": {"collections": [{"name": "alfred_memory_768"}]}})
        if req.method == "POST" and p.endswith("/snapshots"):
            snaps["s1"] = b"QDRANT-SNAPSHOT" * 100
            return httpx.Response(200, json={"result": {"name": "s1"}})
        if req.method == "GET" and p.endswith("/snapshots/s1"):
            assert req.headers.get("api-key") == "qk"
            return httpx.Response(200, content=snaps["s1"])
        if req.method == "DELETE":
            snaps.pop("s1", None)
            return httpx.Response(200, json={"result": True})
        return httpx.Response(404)
    return httpx.MockTransport(handler), snaps


def _setup(tmp: Path, key: str | None = KEY, drive=None):
    data = tmp / "data"
    data.mkdir()
    db = data / "alfred.sqlite3"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE t(x)")
        c.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(1000)])
    with sqlite3.connect(data / "food_cache.sqlite3") as c:                    # cache: fuori dal backup
        c.execute("CREATE TABLE t(x)")
    (data / "router_seed_learned.jsonl").write_text('{"text": "ciao", "experts": []}\n')
    (data / "fastembed").mkdir()
    (data / "fastembed" / "model.onnx").write_bytes(b"0" * 1000)
    proj = data / "progetti"
    (proj / "fam1_marco" / "1-occhiali").mkdir(parents=True)
    (proj / "fam1_marco" / "1-occhiali" / "modello.glb").write_bytes(b"glb" * 100)
    (proj / ".cestino" / "lotto").mkdir(parents=True)
    (proj / ".cestino" / "lotto" / "vecchio.stl").write_bytes(b"x")
    src = bk.Sources(data, bk.find_databases(data, [str(db)]), proj, "http://qdrant:6333", "qk")
    b = bk.Backup(src, data / "backup", key, drive=drive, drive_user="fam1_marco" if drive else None)
    b.qdrant_transport, snaps = _qdrant()
    return b, snaps


async def test_backup_cifrato_su_drive_e_prova_di_ripristino(tmp_path):
    drive = FakeDrive()
    b, snaps = _setup(tmp_path, drive=drive)
    res = await b.run()
    assert res["ok"] and res["file"].endswith(".tar.gz.enc") and res["drive"] == "copiato su Drive"
    assert res["db"] == 1 and res["qdrant"] == 1 and res["progetti"] == 1 and res["data"] == 1
    assert snaps == {}                                   # snapshot tolto da Qdrant dopo il download
    # su Drive arriva il file cifrato, identico a quello sul server
    up = next(iter(drive.files.values()))
    assert up["data"].startswith(bk.MAGIC) and up["data"] == (b.folder / res["file"]).read_bytes()
    # dentro: database, memoria, progetti senza cestino, niente cache né modelli
    plain = io.BytesIO()
    bk.decrypt(io.BytesIO(up["data"]), plain, KEY)
    plain.seek(0)
    with tarfile.open(fileobj=plain, mode="r:gz") as tar:
        names = set(tar.getnames())
    assert {"db/alfred.sqlite3", "qdrant/alfred_memory_768.snapshot", "data/router_seed_learned.jsonl",
            "progetti/fam1_marco/1-occhiali/modello.glb", "manifest.json"} <= names
    assert not any("cestino" in n or "food_cache" in n or "fastembed" in n for n in names)
    v = await b.verify()
    assert v["ok"] and "database integri" in v["message"]
    assert b.problems() == []
    assert "cifrato" in b.summary() and "Google Drive" in b.summary()


async def test_prova_di_ripristino_trova_un_backup_rovinato(tmp_path):
    b, _ = _setup(tmp_path)
    await b.run()
    f = b.files()[-1]
    raw = bytearray(f.read_bytes())
    raw[-100] ^= 0xFF
    f.write_bytes(bytes(raw))
    v = await b.verify()
    assert not v["ok"]
    assert any("prova di ripristino" in p for p in b.problems())


async def test_senza_chiave_resta_sul_server_e_lo_segnala(tmp_path):
    drive = FakeDrive()
    b, _ = _setup(tmp_path, key=None, drive=drive)
    res = await b.run()
    assert res["ok"] and res["file"].endswith(".tar.gz") and drive.files == {}
    assert any("BACKUP_KEY" in p for p in b.problems())
    assert (await b.verify())["ok"]


async def test_drive_senza_permesso_e_backup_vecchio(tmp_path):
    drive = FakeDrive()
    b, _ = _setup(tmp_path, drive=drive)

    async def no_scope(uid):
        return False
    b.has_drive_scope = no_scope
    res = await b.run()
    assert res["ok"] and res["drive"] == "Drive non riuscito"
    assert any("ricollega Google" in p for p in b.problems())
    b.clock = lambda: time.time() + 40 * 3600
    assert any("ore fa" in p for p in b.problems())


async def test_qdrant_irraggiungibile_backup_fallito_e_segnalato(tmp_path):
    b, _ = _setup(tmp_path)
    b.qdrant_transport = httpx.MockTransport(lambda r: httpx.Response(503))
    res = await b.run()
    assert not res["ok"]
    assert any("non è riuscito" in p for p in b.problems())
    assert not list(b.folder.glob("*.part")) and not list(b.folder.glob("backup-*"))


def test_prossimo_orario():
    b = bk.Backup(bk.Sources(Path("."), [], None, None, None), Path("/tmp/x"), at="03:30")
    now = datetime(2026, 12, 14, 2, 0, tzinfo=b.tz)
    assert b.next_run(now) == now.replace(hour=3, minute=30)
    assert b.next_run(now.replace(hour=4)) == (now + timedelta(days=1)).replace(hour=3, minute=30)


# --------------------------------------------------------------------------- DevOps si ripara da solo
class FakeAutonomy:
    def __init__(self):
        self.rows = []

    async def record(self, uid, kind, title, summary, source, result, rule_id=None):
        self.rows.append((uid, kind, title, source, result["status"]))
        return len(self.rows)


def _docker(containers, exits):
    restarted = []

    def handler(req: httpx.Request):
        p = req.url.path
        if p == "/containers/json":
            return httpx.Response(200, json=[{"Id": c["id"] * 3, "Names": ["/" + c["name"]], "State": c["state"],
                                              "Status": c["status"], "Image": "x"} for c in containers])
        if p.endswith("/json"):
            cid = p.split("/")[2]
            return httpx.Response(200, json={"State": exits.get(cid[:12], {})})
        if p.endswith("/restart"):
            restarted.append(p.split("/")[2])
            return httpx.Response(204)
        return httpx.Response(404)
    return Docker("tcp://docker-proxy:2375", httpx.AsyncClient(transport=httpx.MockTransport(handler))), restarted


async def test_devops_riavvia_i_container_caduti_entro_i_limiti(monkeypatch):
    monkeypatch.setenv("DEVOPS_ADMINS", "fam1/marco")
    cs = [{"id": "aaaa", "name": "qdrant", "state": "exited", "status": "Exited (1) 2 minutes ago"},
          {"id": "bbbb", "name": "practiko", "state": "exited", "status": "Exited (1) 1 hour ago"},
          {"id": "cccc", "name": "nginx", "state": "exited", "status": "Exited (143) 1 hour ago"},
          {"id": "dddd", "name": "web", "state": "exited", "status": "Exited (0) 1 hour ago"},
          {"id": "eeee", "name": "redis", "state": "exited", "status": "Exited (137) 5 minutes ago"}]
    exits = {"aaaaaaaaaaaa": {"ExitCode": 1}, "cccccccccccc": {"ExitCode": 143},
             "eeeeeeeeeeee": {"ExitCode": 137, "OOMKilled": True}}
    docker, restarted = _docker(cs, exits)
    d = DevOps(docker=docker)
    d.ignored = {"practiko"}                         # fermato apposta dall'utente
    d.autonomy = FakeAutonomy()
    done = await d.self_heal()
    # qdrant (errore) e redis (memoria esaurita) sì; practiko (ignorato), nginx (docker stop), web (uscita 0) no
    assert sorted(restarted) == ["aaaaaaaaaaaa", "eeeeeeeeeeee"]
    assert any("Ho riavviato qdrant" in x for x in done)
    assert [r[1] for r in d.autonomy.rows] == ["server.restart", "server.restart"]
    assert all(r[0] == "fam1_marco" and r[3] == "devops" and r[4] == "done" for r in d.autonomy.rows)
    # al massimo 2 riavvii all'ora per container: al terzo resta un problema (allarme normale)
    await d.self_heal()
    restarted.clear()
    await d.self_heal()
    assert restarted == []


async def test_devops_riavvio_automatico_spento(monkeypatch):
    monkeypatch.setenv("DEVOPS_AUTO_RESTART", "false")
    docker, restarted = _docker([{"id": "aaaa", "name": "qdrant", "state": "exited", "status": "Exited (1)"}],
                                {"aaaaaaaaaaaa": {"ExitCode": 1}})
    d = DevOps(docker=docker)
    assert await d.self_heal() == [] and restarted == []


async def test_problemi_dei_backup_diventano_problemi_del_server(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVOPS_DOMAINS", "")
    b = bk.Backup(bk.Sources(tmp_path, [], None, None, None), tmp_path / "b", None)
    d = DevOps(docker=Docker(""))
    d.backup = b
    assert any("BACKUP_KEY" in p for p in await d.problems())


async def test_script_di_ripristino_apre_il_backup(tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import backup_restore
    b, _ = _setup(tmp_path)
    res = await b.run()
    out = tmp_path / "ripristino"
    m = backup_restore.open_backup(b.folder / res["file"], out, KEY)
    assert "db/alfred.sqlite3" in m["files"]
    with sqlite3.connect(out / "db" / "alfred.sqlite3") as c:
        assert c.execute("SELECT count(*) FROM t").fetchone()[0] == 1000
    assert (out / "qdrant" / "alfred_memory_768.snapshot").read_bytes().startswith(b"QDRANT")
    with pytest.raises(ValueError):
        backup_restore.open_backup(b.folder / res["file"], tmp_path / "x", "chiave sbagliata")
