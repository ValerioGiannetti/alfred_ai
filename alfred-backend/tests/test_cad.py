"""Laboratorio 3D dell'Officina: script build123d in isolamento, controlli, file nel progetto."""
from __future__ import annotations

import pytest

pytest.importorskip("build123d")
pytest.importorskip("trimesh")

from alfred_agents import projects as pj  # noqa: E402
from alfred_agents.cad import engine  # noqa: E402
from alfred_agents.cad import tools as ct  # noqa: E402
from alfred_agents.project_files import ProjectFiles  # noqa: E402
from alfred_agents.store import Store  # noqa: E402
from alfred_agents.tools import Turn, current_turn  # noqa: E402

UID = "fam_valerio"

CAPSULA = '''
L, W, T = 40, 22, 10.5
parete = 1.2
with BuildPart() as guscio:
    Box(L, W, T)
    fillet(guscio.edges().filter_by(Axis.Z), radius=6)
    offset(amount=-parete, openings=guscio.faces().sort_by(Axis.Z)[0])
with BuildPart() as fondo:
    with Locations((0, 0, -T / 2 - 0.6)):
        Box(L - 2 * parete, W - 2 * parete, 1.2)
result = {"guscio": guscio, "fondo": fondo}
colors = {"guscio": "#3d4148", "fondo": "#8ea08a"}
'''


@pytest.mark.parametrize("code", [
    "import os", "from build123d import *", "open('x')", "x = Box(1,1,1).__class__", "s = '/etc/passwd'",
    "Box(1,1,1).export_stl('a')", "eval('1')", "getattr(Box, 'x')", "Text('a', font_path='x')",
    "class A: pass", "def f():\n    global x", "try:\n    pass\nexcept Exception:\n    pass",
])
def test_recinto_rifiuta(code):
    with pytest.raises(engine.UnsafeCode):
        engine.check(code)


def test_errore_con_riga_e_risultato_mancante(tmp_path):
    r = engine.run("a = 1\nb = Box(10, 10)\n", tmp_path)
    assert "errore" in r and r["riga"] == 2
    r = engine.run("b = Box(10, 10, 10)\n", tmp_path)
    assert "result" in r["errore"]


def test_interferenza(tmp_path):
    code = "a = Box(10, 10, 10)\nb = Pos(5, 0, 0) * Box(10, 10, 10)\nresult = {'a': a, 'b': b}\n"
    r = engine.run(code, tmp_path)
    assert r["interferenze"] and abs(r["interferenze"][0]["volume_mm3"] - 500) < 1


async def test_modello_nel_progetto_cartella_e_app(tmp_path):
    store = await Store(str(tmp_path / "a.db")).open()
    projects = pj.Projects(store.db, ProjectFiles(tmp_path / "progetti"))
    await projects.setup()
    pj.configure(projects)
    tok = current_turn.set(Turn(user_id=UID, tz="Europe/Rome", user_text="fammi il guscio in 3D"))
    try:
        await pj.project_create.ainvoke({"title": "Bracciale", "goal": "battito"})
        bad = await ct.cad_build.ainvoke({"project_id": 1, "name": "capsula", "title": "Capsula",
                                          "code": "x = Box(1, 2)\nresult = x"})
        assert "NON costruito" in bad and "riga 1" in bad
        out = await ct.cad_build.ainvoke({"project_id": 1, "name": "Capsula", "title": "Capsula — guscio e fondo",
                                          "code": CAPSULA, "material": "petg"})
        assert "Modello 3D salvato" in out and "versione 1" in out and "guscio" in out and "interferenza" not in out
        p = await projects.get(UID, 1)
        m = p["cad"][0]
        assert m["name"] == "capsula" and {"assieme.step", "guscio.stl", "fondo.stl", "tavola.png", "modello.glb",
                                           "modello.py"} <= set(m["files"])
        png = await projects.cad_file(UID, m["id"], "tavola.png")
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        assert (await projects.cad_file(UID, m["id"], "modello.glb"))[:4] == b"glTF"
        assert await projects.cad_file("altro_utente", m["id"], "tavola.png") is None
        folder = projects.files.folder(UID, p)
        assert (folder / "cad" / "capsula" / "guscio.stl").stat().st_size > 1000
        assert "## Modelli 3D" in (folder / "README.md").read_text()
        app = (await projects.app_data(UID))["projects"][0]["models"][0]
        assert app["size"] == [40.0, 22.0, 11.7] and app["parts"][0]["name"] == "guscio"
        # stessa richiesta: nuova versione, e l'avviso che lo script non è cambiato
        again = await ct.cad_build.ainvoke({"project_id": 1, "name": "capsula", "title": "Capsula",
                                            "code": CAPSULA, "material": "petg"})
        assert "versione 2" in again and "identico" in again
        assert "versione_precedente.glb" not in (await projects.get(UID, 1))["cad"][0]["files"]   # identico
        # costruzione in diretta e versione precedente per l'ologramma "evoluzione"
        events = []

        async def progress(uid, payload):
            events.append((uid, payload))
        ct.configure_progress(progress)
        try:
            v3 = await ct.cad_build.ainvoke({"project_id": 1, "name": "capsula", "title": "Capsula larga",
                                             "code": CAPSULA.replace("L, W, T = 40, 22, 10.5", "L, W, T = 44, 22, 10.5"),
                                             "material": "petg"})
        finally:
            ct.configure_progress(None)
        assert "versione 3" in v3
        assert [e[1]["stage"] for e in events] == ["building", "done"] and events[0][0] == UID
        assert events[1][1]["version"] == 3 and "guscio" in events[1][1]["parts"]
        files = (await projects.get(UID, 1))["cad"][0]["files"]
        assert "versione_precedente.glb" in files
        assert (await projects.cad_file(UID, m["id"], "versione_precedente.glb"))[:4] == b"glTF"
        read = await ct.cad_read.ainvoke({"project_id": 1, "name": "capsula"})
        assert "L, W, T = 44, 22, 10.5" in read
        assert "cad_id=" in pj.project_text(await projects.get(UID, 1))
        assert await projects.delete_item(UID, 1, "cad", m["id"])
        assert (await projects.get(UID, 1))["cad"] == []
    finally:
        current_turn.reset(tok)
        await store.close()


def test_esempio_della_skill_funziona(tmp_path):
    import re
    from pathlib import Path
    guide = (Path(__file__).parent.parent / "skills" / "officina" / "references" / "cad.md").read_text()
    code = re.search(r"Esempio completo.*?```python\n(.*?)```", guide, re.S).group(1)
    r = engine.run(code, tmp_path)
    assert "errore" not in r, r
    assert [p["nome"] for p in r["pezzi"]] == ["scatola", "coperchio", "pomello"] and r["interferenze"] == []
    assert all(p["valido"] and p["solidi"] == 1 for p in r["pezzi"])


async def test_dal_disegno_al_modello(tmp_path):
    """Progetto con solo il design del bracciale: cad_from_drawing costruisce capsula, fondo e cinturino."""
    store = await Store(str(tmp_path / "a.db")).open()
    projects = pj.Projects(store.db, None)
    await projects.setup()
    pj.configure(projects)
    tok = current_turn.set(Turn(user_id=UID, tz="Europe/Rome", user_text="fammi l'ologramma del bracciale"))
    try:
        await pj.project_create.ainvoke({"title": "Bionny", "goal": "battito"})
        none = await ct.cad_from_drawing.ainvoke({"project_id": 1})
        assert "Nessun disegno" in none
        did, problems = await projects.save_drawing(
            UID, 1, "prodotto", "Bionny 4.0",
            {"template": "bracciale", "pod": {"width": 20}, "strap": {"width": 24},
             "stack": [{"part": "PCB", "mm": 0.8}, {"part": "LiPo", "mm": 4.0, "w": 17, "l": 30}]})
        assert did and not problems
        out = await ct.cad_from_drawing.ainvoke({"project_id": 1})
        assert "Modello 3D salvato" in out and "cinturino" in out and "capsula" in out
        m = (await projects.get(UID, 1))["cad"][0]
        assert m["name"] == "bracciale" and "modello.glb" in m["files"]
    finally:
        current_turn.reset(tok)
        await store.close()


def test_pacchetto_per_il_negozio():
    """Ogni modello ha STL orientati, 3MF e scheda PDF per chi stampa."""
    import io
    import zipfile

    import trimesh

    from alfred_agents.cad.printpack import color_name, oriented
    info = ct._build_sync(CAPSULA, "petg", "Capsula", "Prova · PETG")
    files = info["_files"]
    assert files["scheda_stampa.pdf"][:4] == b"%PDF"
    z = zipfile.ZipFile(io.BytesIO(files["stampa.zip"]))
    names = z.namelist()
    assert "tutti_i_pezzi.3mf" in names and "LEGGIMI.txt" in names and "assieme.step" in names
    for p in info["pezzi"]:
        m = trimesh.load(io.BytesIO(z.read(f"{p['file']}_stampa.stl")), file_type="stl")
        assert abs(m.bounds[0][2]) < 1e-6                     # appoggiato al piano
    box = trimesh.creation.box(extents=(10, 20, 30))
    assert oriented(box, "su +X").extents[2] == pytest.approx(10)   # la faccia +X va sul piano
    assert color_name("#202020").startswith("nero")


WIRING = {"components": [
    {"id": "mcu", "name": "ESP32-C3 SuperMini", "role": "mcu", "pins": ["3V3", "GND", "GPIO8", "GPIO9", "GPIO2"]},
    {"id": "hr", "name": "MAX30102", "pins": ["VIN", "GND", "SDA", "SCL", "INT"]},
    {"id": "r1", "name": "Resistenza 4,7k", "pins": ["1", "2"]},
    {"id": "bat", "name": "LiPo 3,7V", "pins": ["+", "-"]}],
    "nets": [{"name": "3V3", "type": "power", "pins": ["mcu.3V3", "hr.VIN", "r1.1", "bat.+"]},
             {"name": "GND", "type": "gnd", "pins": ["mcu.GND", "hr.GND", "bat.-"]},
             {"name": "SDA", "pins": ["mcu.GPIO8", "hr.SDA", "r1.2"]}, {"name": "SCL", "pins": ["mcu.GPIO9", "hr.SCL"]},
             {"name": "INT", "pins": ["mcu.GPIO2", "hr.INT"]}]}


def test_pcb_kicad():
    """Dallo schema dei collegamenti al progetto KiCad: file validi, reti giuste sui pad, avvisi sul pinout."""
    import io
    import os
    import tempfile
    import zipfile

    from kiutils.board import Board
    from kiutils.schematic import Schematic

    from alfred_agents.pcb import generate
    cfg = {"mcu": {"rows": 2, "row_spacing_mm": 15.24,
                   "pinout": ["5V", "GND", "3V3", "GPIO4", "GPIO3", "GPIO2", "GPIO1", "GPIO0",
                              "GPIO5", "GPIO6", "GPIO7", "GPIO8", "GPIO9", "GPIO10", "GPIO20", "GPIO21"]}}
    files, s = generate(WIRING, "Prova", "prova", cfg)
    refs = {p["id"]: p for p in s["parts"]}
    assert refs["mcu"]["footprint"] == "Alfred:Modulo_2x8_15.24mm" and refs["r1"]["footprint"].startswith("Resistor_SMD")
    assert refs["bat"]["footprint"].startswith("Connector_JST")
    assert any("MAX30102" in w and "NON indicato" in w for w in s["warnings"])       # pinout del sensore mancante
    with tempfile.TemporaryDirectory() as d:
        zipfile.ZipFile(io.BytesIO(files["pcb.zip"])).extractall(d)
        base = os.path.join(d, "prova")
        b = Board.from_file(os.path.join(base, "prova.kicad_pcb"))
        sch = Schematic.from_file(os.path.join(base, "prova.kicad_sch"))
        assert os.path.exists(os.path.join(base, "Alfred.pretty", "Modulo_2x8_15.24mm.kicad_mod"))
        assert os.path.exists(os.path.join(base, "fp-lib-table")) and os.path.exists(os.path.join(base, "sym-lib-table"))
    u1 = next(f for f in b.footprints if f.entryName.startswith("Modulo"))
    pad_nets = {pd.number: (pd.net.name if pd.net else "") for pd in u1.pads}
    assert pad_nets["3"] == "3V3" and pad_nets["2"] == "GND" and pad_nets["12"] == "SDA" and pad_nets["1"] == ""
    assert {lb.text for lb in sch.labels} == {"3V3", "GND", "SDA", "SCL", "INT"}
    assert len(sch.noConnects) == 11                                                   # pin del modulo non usati
    csv_rows = files["connessioni.csv"].decode().splitlines()
    assert csv_rows[0] == "rete;riferimento;componente;pin;pad" and any("Resistenza 4,7k" in r for r in csv_rows)
    # contorno troppo piccolo → avviso
    _, s2 = generate(WIRING, "Prova", "prova", cfg, (20, 15))
    assert any("non entrano nel contorno" in w for w in s2["warnings"])


async def test_pcb_nel_progetto(tmp_path):
    store = await Store(str(tmp_path / "a.db")).open()
    projects = pj.Projects(store.db, None)
    await projects.setup()
    pj.configure(projects)
    from alfred_agents.pcb import project_pcb
    tok = current_turn.set(Turn(user_id=UID, tz="Europe/Rome", user_text="fammi il pcb"))
    try:
        await pj.project_create.ainvoke({"title": "Bionny", "goal": "battito"})
        assert "Serve prima lo schema" in await project_pcb.ainvoke({"project_id": 1})
        did, probs = await projects.save_drawing(UID, 1, "collegamenti", "Collegamenti", WIRING)
        assert did and not probs
        out = await project_pcb.ainvoke({"project_id": 1, "name": "scheda principale",
                                         "parts": {"mcu": {"rows": 2, "row_spacing_mm": 15.24}}})
        assert "Circuito stampato «scheda-principale» salvato (versione 1" in out and "DA VERIFICARE" in out
        data = await projects.app_data(UID)
        b = data["projects"][0]["pcbs"][0]
        assert b["parts"] == 4 and b["nets"] == 5
        name, z = await projects.pcb_zip(UID, b["id"])
        assert name == "scheda-principale" and z[:2] == b"PK"
        assert await projects.pcb_zip("altro", b["id"]) is None
        assert await projects.delete_item(UID, 1, "pcb", b["id"])
    finally:
        current_turn.reset(tok)
        await store.close()
