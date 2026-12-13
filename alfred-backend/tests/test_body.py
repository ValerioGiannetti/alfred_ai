"""Scansione del corpo: calcoli, limiti di sicurezza, avatar, archivio e file."""
from __future__ import annotations

import base64
import io

import numpy as np
import pytest

from alfred_agents.body import avatar
from alfred_agents.body.assess import Measures, assess, navy_bf
from alfred_agents.body.scan import clean_vision, run_scan, shrink_jpeg, summary
from alfred_agents.body.store import BodyStore
from alfred_agents.store import Store


def man(**kw):
    d = dict(sex="m", age=38, height_cm=178, weight_kg=86, waist_cm=94, neck_cm=39, activity="moderato",
             goal="dimagrire", training_years=1)
    d.update(kw)
    return Measures(**d)


def test_marina_e_obiettivi():
    assert navy_bf(man()) == pytest.approx(22.2, abs=0.2)
    r = assess(man())
    p = r["piano"]
    assert r["massa_magra_kg"] + r["massa_grassa_kg"] == pytest.approx(86, abs=0.1)
    assert p["grasso_obiettivo_percento"] == 15 and 6 < p["grasso_da_perdere_kg"] < 9
    assert p["ritmo_kg_settimana"] <= 0.0075 * 86 + 1e-9 and p["calorie_giorno"] >= 1500
    f = assess(Measures(sex="f", age=30, height_cm=165, weight_kg=68, waist_cm=78, neck_cm=32, hip_cm=102,
                        goal="dimagrire"))
    assert 25 < f["grasso_percento"] < 40 and f["piano"]["calorie_giorno"] >= 1200


def test_limiti_di_sicurezza():
    minor = assess(Measures(sex="f", age=16, height_cm=165, weight_kg=48, waist_cm=62, neck_cm=30, hip_cm=88,
                            goal="dimagrire"))
    assert minor["piano"]["obiettivo"] == "mantenimento" and "18 anni" in minor["avvisi"][0]
    thin = assess(man(weight_kg=55, waist_cm=70, neck_cm=37))
    assert thin["piano"]["obiettivo"] == "mantenimento"
    with pytest.raises(ValueError):
        assess(man(height_cm=500))
    lean = assess(man(goal="massa", training_years=5))
    assert lean["piano"]["muscolo_al_mese_kg"] == pytest.approx(0.1)


def test_foto_in_disaccordo_e_pulizia():
    r = assess(man(visual_bf=(10, 13)))
    assert any("foto" in a for a in r["avvisi"])
    v = clean_vision({"grasso_stimato_percento": [80, 90], "postura": ["spalle in avanti"] * 9, "extra": "x"})
    assert "grasso_stimato_percento" not in v and len(v["postura"]) == 5 and "extra" not in v


def test_foto_ridotta_senza_exif():
    from PIL import Image
    im = Image.new("RGB", (3000, 2000), (200, 100, 50))
    buf = io.BytesIO()
    exif = Image.Exif()
    exif[0x010F] = "Telefono"
    im.save(buf, "JPEG", exif=exif)
    data, b64 = shrink_jpeg(base64.b64encode(buf.getvalue()).decode())
    out = Image.open(io.BytesIO(data))
    assert max(out.size) == 1280 and not out.getexif()


def test_avatar_obiettivo_piu_snello():
    c = avatar.circumferences("m", 178, 86, 22.2, 94, 39, None)
    t = avatar.target_circumferences(c, 7.3, 0.5, "m")
    assert t["vita"] < c["vita"] and t["braccio"] <= c["braccio"] + 0.5
    m = avatar.body_mesh(178, c, "m")
    assert abs(m.bounds[1][2] - 1.78) < 0.03 and len(m.faces) > 2000
    assert avatar.glb(m)[:4] == b"glTF"


async def test_scansione_archivio_e_file(tmp_path):
    store = await Store(str(tmp_path / "a.db")).open()
    bs = BodyStore(store.db)
    await bs.setup()
    res, files = run_scan(man(), {"grasso_stimato_percento": [20, 25], "priorita_allenamento": ["dorso"]}, None)
    assert {"avatar_oggi.glb", "avatar_obiettivo.glb", "confronto.png"} <= set(files)
    sid = await bs.add("u1", {"weight_kg": 86, "waist_cm": 94}, None, res, {**files, "foto_fronte.jpg": b"jpg"})
    res2, _ = run_scan(man(weight_kg=83, waist_cm=91), None, await bs.latest("u1"))
    d = res2["rispetto_alla_scansione_precedente"]
    assert d["peso_kg"] == -3 and d["vita_cm"] == -3 and d["grasso_percento"] < 0
    assert "Dall'ultima scansione" in summary(res2, None)
    assert await bs.file("u1", sid, "foto_fronte.jpg") == b"jpg"
    assert await bs.file("altro", sid, "foto_fronte.jpg") is None
    assert await bs.delete("u1") == 1 and await bs.list("u1") == []
    await store.close()


# ---------------------------------------------------------------- dal WebSocket al file scaricabile

@pytest.fixture
def body_env(tmp_path):
    from contextlib import asynccontextmanager

    from fastapi.testclient import TestClient
    from langgraph.checkpoint.memory import InMemorySaver

    import rest_new
    from alfred_agents.auth import Authenticator, token_hash
    from alfred_agents.config import Settings
    from alfred_agents.graph import build_graph
    from alfred_agents.service import AlfredService
    from alfred_agents.skills import SkillRegistry
    from alfred_concierge import BookingManager, ConciergeHandler, HandoffProvider
    from test_backend import ROOT, FakeAnalyzer, FakeBrain, FakeConciergeService, FakeMemory

    @asynccontextmanager
    async def services():
        users = ",".join(f"{token_hash(t)}={u}" for t, u in (("t1", "fam/marco"), ("t2", "fam/anna")))
        settings = Settings(db_path=str(tmp_path / "a.db"), checkpoint_db=str(tmp_path / "c.db"),
                            skills_dir=ROOT / "skills", users=users)
        store = await Store(settings.db_path).open()
        registry = SkillRegistry(settings.skills_dir)
        concierge = ConciergeHandler(FakeConciergeService(), BookingManager([HandoffProvider()]))
        graph = build_graph(FakeBrain(), registry, history_kept=8, checkpointer=InMemorySaver())
        svc = AlfredService(settings, store, FakeMemory(), registry, FakeBrain(), graph, concierge, FakeAnalyzer())
        svc.bodyscans = BodyStore(store.db)
        await svc.bodyscans.setup()

        async def vision(images):
            assert images and images[0][1] == "image/jpeg"
            return {"grasso_stimato_percento": [19, 24], "priorita_allenamento": ["dorso"]}
        svc.body_vision = vision
        yield Authenticator(settings.users), svc
        await store.close()

    with TestClient(rest_new.create_app(services)) as client:
        yield client


def test_scansione_via_websocket(body_env):
    from PIL import Image
    from test_backend import connect, send
    buf = io.BytesIO()
    Image.new("RGB", (600, 900), (120, 110, 100)).save(buf, "JPEG")
    photo = base64.b64encode(buf.getvalue()).decode()

    def next_of(ws, t):
        for _ in range(20):
            f = ws.receive_json()
            if f["type"] in (t, "error"):
                return f
        raise AssertionError(t)

    with connect(body_env, "t1") as ws:
        send(ws, "bodyscan.run", {"front": photo, "sex": "m", "age": 38, "heightCm": 178, "weightKg": 86,
                                  "waistCm": 94, "neckCm": 39, "goal": "dimagrire", "trainingYears": 1}, "s1")
        r = next_of(ws, "bodyscan.result")
        assert r["type"] == "bodyscan.result", r
        scan = r["payload"]["scan"]
        assert 20 < scan["bodyFat"] < 24 and scan["plan"]["calorie_giorno"] >= 1500
        assert {"foto_fronte.jpg", "avatar_oggi.glb", "confronto.png"} <= set(scan["files"])
        assert "dorso" in scan["vision"]["priorita_allenamento"]
        # dati non validi → errore leggibile
        send(ws, "bodyscan.run", {"sex": "m", "age": 38, "heightCm": 600, "weightKg": 86})
        assert next_of(ws, "bodyscan.result")["payload"]["domain"] == "bodyscan"
    sid = scan["id"]
    ok = body_env.get(f"/files/body/{sid}/avatar_oggi.glb", headers={"Authorization": "Bearer t1"})
    assert ok.status_code == 200 and ok.content[:4] == b"glTF"
    assert body_env.get(f"/files/body/{sid}/foto_fronte.jpg", headers={"Authorization": "Bearer t2"}).status_code == 404
    assert body_env.get(f"/files/body/{sid}/foto_fronte.jpg").status_code == 401
    assert body_env.get(f"/files/body/{sid}/..%2Fa.db", headers={"Authorization": "Bearer t1"}).status_code == 404
    with connect(body_env, "t1") as ws:
        send(ws, "bodyscan.delete", {"id": sid})
        assert next_of(ws, "bodyscan.data")["payload"]["scans"] == []


# ---------------------------------------------------------------- scansione 3D dal video a 360°

def test_ricostruzione_dal_giro():
    """Manichino con un segno rosso che gira davanti a una camera: forma, giro, verso e colori tornano."""
    from alfred_agents.body.synth import frames, seg

    from alfred_agents.body.capture import morph_to_target, reconstruct
    for sign in (1, -1):
        fr = frames(n=24, sign=sign)
        fr += frames(n=24, sign=sign)[:3]                 # un po' più di un giro: si chiude da solo
        r = reconstruct(fr, 178, segment=seg())
        info, m, c = r["info"], r["mesh"], r["colors"]
        assert info["fotogrammi_del_giro"] == 24 and info["verso"] == ("antiorario" if sign > 0 else "orario")
        assert abs(info["altezza_ricostruita_cm"] - 178) < 2
        assert abs(info["circonferenze_sagoma_cm"]["vita"] - 88) < 4
        red = (c[:, 0] > 150) & (c[:, 1] < 90) & (c[:, 2] < 90)
        x, y, z = m.vertices[red].mean(0)
        assert red.sum() > 20 and x > 0.05 and y < -0.08 and abs(z - 1.28) < 0.06   # davanti, a destra, al petto
    c_now = avatar.circumferences("m", 178, 80, 18, 88, 38, None)
    slim = morph_to_target(m, c_now, avatar.target_circumferences(c_now, 6, 0, "m"))
    def width_at(mesh, zz):
        v = mesh.vertices[np.abs(mesh.vertices[:, 2] - zz) < 0.01]
        v = v[np.abs(v[:, 0]) < 0.2]
        return v[:, 1].max() - v[:, 1].min()
    assert width_at(slim, 1.10) < width_at(m, 1.10) - 0.01            # la pancia si riduce


def test_ripresa_senza_persona():
    from alfred_agents.body.capture import reconstruct
    empty = [np.full((640, 360, 3), 235, np.uint8)] * 14
    with pytest.raises(ValueError, match="non trovo la persona"):
        reconstruct(empty, 178, segment=lambda im: np.zeros(im.shape[:2], bool))


def test_scansione_3d_via_websocket(body_env, monkeypatch):
    from alfred_agents.body.synth import frames, seg
    from test_backend import connect, send

    from alfred_agents.body import capture
    monkeypatch.setattr(capture, "default_segmenter", lambda: seg())
    fr = [base64.b64encode(capture.frame_jpeg(f, 92)).decode() for f in frames(n=20)]

    with connect(body_env, "t1") as ws:
        send(ws, "bodyscan.run", {"frames": fr, "sex": "m", "age": 38, "heightCm": 178, "weightKg": 86,
                                  "waistCm": 94, "neckCm": 39, "goal": "dimagrire"}, "s3")
        for _ in range(20):
            f = ws.receive_json()
            if f["type"] in ("bodyscan.result", "error"):
                break
        assert f["type"] == "bodyscan.result", f
    scan = f["payload"]["scan"]
    assert {"avatar_reale.glb", "avatar_reale_obiettivo.glb", "foto_fronte.jpg", "foto_lato.jpg"} <= set(scan["files"])
    assert scan["scan3d"]["motore"] == "cpu" and scan["scan3d"]["fotogrammi_del_giro"] >= 18
    glb = body_env.get(f"/files/body/{scan['id']}/avatar_reale.glb", headers={"Authorization": "Bearer t1"})
    assert glb.status_code == 200 and glb.content[:4] == b"glTF"


async def test_worker_gpu_e_ripiego():
    """Il client del worker legge il PLY colorato; se il worker sbaglia, torna None (si ricostruisce su CPU)."""
    import httpx

    from alfred_agents.body.gpu import remote_reconstruct, to_ply
    m = avatar.body_mesh(178, avatar.circumferences("m", 178, 80, 18, 88, 38, None), "m")
    cols = np.tile([[10, 200, 30]], (len(m.vertices), 1)).astype(np.uint8)
    ply = base64.b64encode(to_ply(m, cols)).decode()

    def ok(req):
        assert req.headers["Authorization"] == "Bearer seg"
        return httpx.Response(200, json={"ply": ply, "info": {"secondi": 3}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(ok)) as c:
        r = await remote_reconstruct("http://gpu", "seg", ["x"] * 12, 178, client=c)
    assert r["info"]["motore"] == "gpu" and len(r["mesh"].vertices) == len(m.vertices)
    assert tuple(r["colors"][0]) == (10, 200, 30)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(500))) as c:
        assert await remote_reconstruct("http://gpu", "seg", ["x"] * 12, 178, client=c) is None


def test_segmentazione_ripiega_su_grabcut_se_u2net_non_si_apre(monkeypatch, tmp_path):
    """Modello U²-Net presente ma inutilizzabile (es. permessi 600 di root): la scansione non deve fallire."""
    import numpy as np
    from alfred_agents.body import capture
    model = tmp_path / "u2net.onnx"
    model.write_bytes(b"non un modello")
    monkeypatch.setattr(capture, "SEG_MODEL", str(model))
    monkeypatch.setattr(capture, "_U2NET_BROKEN", False)

    def broken(img):
        raise PermissionError("Permission denied: u2net.onnx")
    monkeypatch.setattr(capture, "_u2net", broken)
    monkeypatch.setattr(capture, "_grabcut", lambda img: np.ones(img.shape[:2], bool))
    seg = capture.default_segmenter()
    img = np.zeros((40, 30, 3), np.uint8)
    assert seg(img).all() and capture._U2NET_BROKEN       # prima volta: errore → GrabCut
    assert seg(img).all()                                  # le volte dopo: direttamente GrabCut
