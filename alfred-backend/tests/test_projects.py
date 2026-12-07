"""Officina (progetti) e dati di salute da Health Connect."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from alfred_agents import projects as pj
from alfred_agents.health import HealthData, health_text
from alfred_agents.overview import overview_text, signals
from alfred_agents.service import AlfredService
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn

UID = "fam_valerio"


@pytest.fixture
async def env(tmp_path):
    store = await Store(str(tmp_path / "a.db")).open()
    projects = pj.Projects(store.db)
    await projects.setup()
    health = HealthData(store.db)
    await health.setup()
    yield projects, health, store
    await store.close()


def _turn(text="", uid=UID):
    t = Turn(user_id=uid, tz="Europe/Rome", user_text=text)
    return t, current_turn.set(t)


async def test_progetto_bracciale_dai_tool(env):
    projects, _, _ = env
    pj.configure(projects)
    turn, tok = _turn("voglio costruire un bracciale con sensori")
    try:
        out = await pj.project_create.ainvoke({
            "title": "Bracciale sensori", "goal": "battito e passi su Health Connect, budget 40 €",
            "parts": [{"name": "Seeed XIAO ESP32-S3", "price": 7.5, "url": "https://wiki.seeedstudio.com/xiao"},
                      {"name": "MAX30102", "qty": 1, "price": 4},
                      {"name": "LiPo 150 mAh", "url": "ftp://no"}],
            "steps": [{"title": "Prova il sensore su breadboard"}, {"title": "Firmware BLE Heart Rate"}]})
        assert "id=1" in out and turn.projects_changed
        p = await projects.get(UID, 1)
        assert p["cost"] == 11.5 and p["parts"][2]["url"] is None and p["next_step"] == "Prova il sensore su breadboard"
        await pj.project_steps_add.ainvoke({"project_id": 1, "steps": [{"title": "Saldatura"}], "after": 1})
        assert [s["title"] for s in (await projects.get(UID, 1))["steps"]] == [
            "Prova il sensore su breadboard", "Saldatura", "Firmware BLE Heart Rate"]
        await pj.project_step_done.ainvoke({"project_id": 1, "step_idx": 1})
        await pj.project_part_update.ainvoke({"project_id": 1, "part_id": 2, "status": "ordinato"})
        # il firmware: stesso titolo = nuova versione, non una nota in più
        await pj.project_note_save.ainvoke({"project_id": 1, "kind": "codice", "title": "Firmware v1",
                                            "body": "void setup(){}", "lang": "cpp"})
        await pj.project_note_save.ainvoke({"project_id": 1, "kind": "codice", "title": "firmware v1",
                                            "body": "void setup(){ Serial.begin(115200); }", "lang": "cpp"})
        p = await projects.get(UID, 1)
        assert len(p["notes"]) == 1 and "Serial.begin" in p["notes"][0]["body"]
        shown = await pj.project_show.ainvoke({"project_id": 1})
        assert "✓ 1. Prova il sensore" in shown and "part_id=2 · 1× MAX30102 · 4.00 € · ordinato" in shown
        assert "Serial.begin" in await pj.project_note_read.ainvoke({"note_id": p["notes"][0]["id"]})
        ov = await projects.overview(UID)
        assert ov == [{"title": "Bracciale sensori", "done": 1, "total": 3, "next": "Saldatura", "ordered": 1}]
        # eliminare solo se chiesto
        assert "NON eliminato" in await pj.project_delete.ainvoke({"project_id": 1, "what": "part", "item_id": 3})
    finally:
        current_turn.reset(tok)
    turn, tok = _turn("togli la batteria dalla lista")
    try:
        assert await pj.project_delete.ainvoke({"project_id": 1, "what": "part", "item_id": 3}) == "Eliminato."
    finally:
        current_turn.reset(tok)
    turn, tok = _turn("mostra", uid="fam_altro")                       # i progetti sono personali
    try:
        assert await pj.project_show.ainvoke({"project_id": 1}) == "Progetto non trovato."
    finally:
        current_turn.reset(tok)


async def test_messaggi_dell_app_officina(env):
    projects, _, _ = env
    pid = await projects.create(UID, "Bracciale", None)
    await projects.add_steps(UID, pid, [{"title": "A"}, {"title": "B"}])
    sent, errors = [], []
    conn = SimpleNamespace(user=SimpleNamespace(id=UID), send=lambda e: _append(errors, e))
    svc = SimpleNamespace(projects=projects, overview=None,
                          hub=SimpleNamespace(broadcast=lambda uid, e: _append(sent, e)))
    svc._projects_env = lambda uid: AlfredService._projects_env(svc, uid)
    await AlfredService.on_projects(svc, conn, {"type": "projects.update",
                                                "payload": {"op": "step", "projectId": pid, "idx": 2, "done": True}})
    data = sent[-1]["payload"]["projects"][0]
    assert sent[-1]["type"] == "projects.data" and data["steps"][1]["done"] and data["nextStep"] == "A"
    await AlfredService.on_projects(svc, conn, {"type": "projects.update", "payload": {"op": "boh", "projectId": pid}})
    assert errors[-1]["payload"]["code"] == "bad_request"
    await AlfredService.on_projects(svc, conn, {"type": "projects.update", "payload": {"op": "delete", "projectId": pid}})
    assert sent[-1]["payload"]["projects"] == []


async def _append(lst, e):
    lst.append(e)
    return True


async def test_health_connect(env):
    _, health, _ = env
    today = date(2026, 12, 4)
    days = [{"date": f"2026-12-{d:02d}", "steps": 8000 + d, "sleepMin": 450, "restingHr": 58} for d in range(1, 4)]
    days.append({"date": "2026-12-04", "steps": 1200, "sleepMin": 320, "sleepStart": "01:40", "sleepEnd": "07:00",
                 "restingHr": 999, "sources": ["com.alfred.app", "com.google.android.apps.fitness"]})
    days.append({"date": "boh", "steps": 1})
    assert await health.save(UID, days) == 4
    h = await health.overview(UID, today)
    assert h["sleep_min"] == 320 and h["resting_hr"] is None            # 999 bpm scartato
    assert h["avg_steps"] == 8002 and h["avg_sleep_min"] == 450
    txt = health_text(h)
    assert "sonno stanotte 5h20 (01:40–07:00), di solito 7h30" in txt and "passi oggi 1200 (media 8002)" in txt
    data = {"now": "2026-12-04 17:30", "tz": "Europe/Rome", "health": h, "plans": {},
            "projects": [{"title": "Bracciale", "done": 1, "total": 3, "next": "Saldatura", "ordered": 1}]}
    ov = overview_text(data)
    assert "Salute da Health Connect (valori indicativi, non diagnosi): sonno stanotte 5h20" in ov
    assert "Progetto Bracciale: passi 1/3, prossimo: Saldatura, 1 componenti in arrivo" in ov
    assert [s.kind for s in signals(data)] == ["low-steps"]
    data.update(now="2026-12-04 09:00", plans={"training": [{"time": "18:30", "title": "Pesi"}]})
    assert [s.kind for s in signals(data)] == ["sleep-training"]
    await health.clear(UID)
    assert await health.overview(UID, today) is None


async def test_health_sync_dal_telefono(env):
    _, health, _ = env
    invalidated = []
    svc = SimpleNamespace(health=health, overview=SimpleNamespace(invalidate=invalidated.append))
    conn = SimpleNamespace(user=SimpleNamespace(id=UID), send=lambda e: _append([], e))
    await AlfredService.on_health(svc, conn, {"payload": {"days": [{"date": "2026-12-04", "steps": 5000}]}})
    assert (await health.recent(UID, date(2026, 12, 4)))[0]["steps"] == 5000 and invalidated == [UID]
    await AlfredService.on_health(svc, conn, {"payload": {"clear": True}})
    assert await health.recent(UID, date(2026, 12, 4)) == []


# --------------------------------------------------------------------------- cartelle sul server
from alfred_agents import project_files as pf  # noqa: E402


def test_percorsi_sicuri():
    assert pf.safe_relpath("firmware/src/main.cpp") == "firmware/src/main.cpp"
    assert pf.safe_relpath("firmware\\bracciale.ino") == "firmware/bracciale.ino"
    for bad in ("../etc/passwd", "/root/x", "a/../../b", "README.md", "a/b/c/d/e.txt", "file con spazi.cpp",
                ".nascosto", ""):
        assert pf.safe_relpath(bad) is None, bad
    assert pf.note_path({"kind": "codice", "title": "Firmware ESP32 v1", "lang": "arduino", "id": 3}) == \
        "codice/firmware-esp32-v1.ino"
    assert pf.note_path({"kind": "schema", "title": "Collegamenti", "id": 4}) == "schemi/collegamenti.md"
    assert pf.note_path({"kind": "codice", "title": "x", "filename": "../x", "lang": "py", "id": 5}) == "codice/x.py"


async def test_progetto_scritto_come_cartella(env, tmp_path):
    projects, _, _ = env
    projects.files = pf.ProjectFiles(tmp_path / "progetti")
    pj.configure(projects)
    turn, tok = _turn("voglio un bracciale")
    try:
        out = await pj.project_create.ainvoke({
            "title": "Bracciale sensori", "goal": "battito e passi",
            "parts": [{"name": "XIAO ESP32-S3", "price": 7.5, "url": "https://wiki.seeedstudio.com/xiao"}],
            "steps": [{"title": "Prova su breadboard"}]})
        assert "Cartella sul server: progetti/fam_valerio/1-bracciale-sensori/" in out
        out = await pj.project_note_save.ainvoke({"project_id": 1, "kind": "codice", "title": "Firmware",
                                                  "body": "void setup(){}", "lang": "cpp",
                                                  "filename": "firmware/src/main.cpp"})
        assert out.endswith("File sul server: progetti/fam_valerio/1-bracciale-sensori/firmware/src/main.cpp")
        await pj.project_note_save.ainvoke({"project_id": 1, "kind": "codice", "title": "Config PlatformIO",
                                            "body": "[env:xiao]", "lang": "ini", "filename": "firmware/platformio.ini"})
        await pj.project_note_save.ainvoke({"project_id": 1, "kind": "fonte", "title": "Datasheet MAX30102",
                                            "body": "https://www.analog.com/max30102"})
        bad = await pj.project_note_save.ainvoke({"project_id": 1, "kind": "nota", "title": "Appunti",
                                                  "body": "ok", "filename": "../../fuori.txt"})
        assert "non era valido" in bad
    finally:
        current_turn.reset(tok)
    root = tmp_path / "progetti" / "fam_valerio" / "1-bracciale-sensori"
    assert (root / "firmware" / "src" / "main.cpp").read_text() == "void setup(){}"
    assert (root / "firmware" / "platformio.ini").read_text() == "[env:xiao]"
    assert (root / "note" / "appunti.md").exists() and not (tmp_path / "fuori.txt").exists()
    readme = (root / "README.md").read_text()
    assert "- [ ] 1. Prova su breadboard" in readme and "[`firmware/src/main.cpp`](firmware/src/main.cpp)" in readme
    assert "analog.com" in (root / "fonti.md").read_text()
    assert "XIAO ESP32-S3;7,50;da comprare" in (root / "componenti.csv").read_text()
    # stesso filename = nuova versione dello stesso file, non una nota in più
    await projects.save_note(UID, 1, "codice", "Firmware v2", "void loop(){}", "cpp", None, "firmware/src/main.cpp")
    assert (root / "firmware" / "src" / "main.cpp").read_text() == "void loop(){}"
    assert len([n for n in (await projects.get(UID, 1))["notes"] if n["kind"] == "codice"]) == 2
    # passo fatto → README aggiornato; nessuna cartella temporanea lasciata
    await projects.set_step(UID, 1, 1, True)
    assert "- [x] 1. Prova su breadboard" in (root / "README.md").read_text()
    assert not list((tmp_path / "progetti" / "fam_valerio").glob(".tmp-*"))
    # progetto eliminato → cartella via
    await projects.delete(UID, 1)
    assert not root.exists()


async def test_titolo_cambiato_e_esportazione_iniziale(env, tmp_path):
    projects, _, store = env
    pid = await projects.create(UID, "Stazione meteo", None)        # senza cartelle: files è None
    projects.files = pf.ProjectFiles(tmp_path / "p")
    assert await projects.export_all() == 1
    base = tmp_path / "p" / "fam_valerio"
    assert (base / f"{pid}-stazione-meteo" / "README.md").exists()
    await store.db.execute("UPDATE projects SET title='Meteo balcone' WHERE id=?", (pid,))
    await store.db.commit()
    await projects.set_status(UID, pid, "paused")
    assert [d.name for d in base.iterdir()] == [f"{pid}-meteo-balcone"]


async def test_migrazione_colonna_filename(tmp_path):
    import aiosqlite
    db = await aiosqlite.connect(tmp_path / "old.db")
    await db.executescript(pj.SCHEMA.replace("lang TEXT, updated", "lang TEXT, updated"))
    await db.execute("ALTER TABLE project_notes RENAME TO tmp")
    await db.execute("CREATE TABLE project_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, "
                     "kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, lang TEXT, updated INTEGER NOT NULL)")
    await db.commit()
    await pj.Projects(db).setup()
    cur = await db.execute("PRAGMA table_info(project_notes)")
    assert "filename" in {r[1] for r in await cur.fetchall()}
    await pj.Projects(db).setup()                                   # seconda volta: nessun errore
    await db.close()
