"""Disegni dell'Officina: il modello descrive in JSON, il server impagina l'SVG e lo salva nel progetto."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from alfred_agents import drawings as dr
from alfred_agents import projects as pj
from alfred_agents.project_files import ProjectFiles
from alfred_agents.store import Store
from alfred_agents.tools import Turn, current_turn

UID = "fam_valerio"
SPECS = json.loads((Path(__file__).parent / "data" / "bracciale_disegni.json").read_text())


def _texts(svg: str) -> list[str]:
    root = ET.fromstring(svg)                 # SVG ben formato
    return [t.text for t in root.iter("{http://www.w3.org/2000/svg}text")]


@pytest.mark.parametrize("kind", dr.KINDS)
def test_disegni_del_bracciale(kind):
    svg, problems = dr.render(kind, SPECS[kind])
    assert problems == []
    texts = _texts(svg)
    assert SPECS[kind]["title"] in texts and "Alfred · Officina" in texts
    if kind == "collegamenti":
        assert {"ESP32-C3 SuperMini", "GPIO8", "SDA", "GND", "3V3"} <= set(texts)
    elif kind == "blocchi":
        assert {"Bracciale", "Telefono", "Server", "Bluetooth LE"} <= set(texts)
    elif kind == "vista":
        assert {"42", "34", "12", "Custodia PETG", "misure in mm"} <= set(texts)
    else:
        assert {"Fronte", "Profilo", "Retro", "Grafite", "Sabbia", "Notte", "72"} <= set(texts)
        assert "Materiali e finiture" in texts and "Caratteristiche" in texts


def test_i_fili_non_attraversano_il_microcontrollore():
    svg, _ = dr.render("collegamenti", SPECS["collegamenti"])
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    hub = next(r for r in root.iter(ns + "rect") if r.get("stroke") == dr.ORANGE and r.get("fill") == "#fff4ea")
    x0, y0 = float(hub.get("x")), float(hub.get("y"))
    x1, y1 = x0 + float(hub.get("width")), y0 + float(hub.get("height"))
    for pl in root.iter(ns + "polyline"):
        if pl.get("stroke-width") != "2":
            continue
        pts = [tuple(map(float, p.split(","))) for p in pl.get("points").split()]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            if ay == by and y0 < ay < y1:     # tratto orizzontale all'altezza del micro: non deve passarci sopra
                assert max(ax, bx) <= x0 + 0.5 or min(ax, bx) >= x1 - 0.5


def test_errori_spiegati_al_modello():
    _, p = dr.render("collegamenti", {"components": [{"id": "mcu"}], "nets": [{"name": "SDA", "pins": ["mcu.GPIO8",
                                                                                                       "imu.SDA"]}]})
    assert any("'imu' non c'è" in x for x in p)
    _, p = dr.render("collegamenti", {"components": [{"id": "a"}, {"id": "b"}], "nets": [{"pins": ["a-1", "b.2"]}]})
    assert any("componente.PIN" in x for x in p)
    _, p = dr.render("blocchi", {"blocks": [{"id": "a"}], "links": [{"from": "a", "to": "z"}]})
    assert any("inesistente" in x for x in p)
    _, p = dr.render("vista", {"views": [{"shapes": [{"type": "rect", "x": 0, "y": 0, "w": -3, "h": 2},
                                                      {"type": "stella"}, {"type": "circle", "cx": "a", "cy": 0,
                                                                            "d": 4}]}]})
    assert any("positivi" in x for x in p) and any("sconosciuto" in x for x in p) and any("numero" in x for x in p)
    assert dr.render("schizzo", {})[1] and dr.render("vista", [])[1]


def test_quote_sempre_fuori_e_leggibili():
    svg, _ = dr.render("vista", {"views": [{"shapes": [
        {"type": "rect", "x": 0, "y": 0, "w": 100, "h": 50},
        {"type": "dim", "x1": 100, "y1": 0, "x2": 100, "y2": 50, "offset": -10}]}]})   # segno "sbagliato"
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    piece = next(r for r in root.iter(ns + "rect") if r.get("width") and r.get("fill") == "none")
    right = float(piece.get("x")) + float(piece.get("width"))
    label = next(t for t in root.iter(ns + "text") if t.text == "50")
    assert float(label.get("x")) > right and "rotate(-90" in label.get("transform")


async def test_disegno_salvato_nel_progetto_e_sul_server(tmp_path):
    store = await Store(str(tmp_path / "a.db")).open()
    projects = pj.Projects(store.db, ProjectFiles(tmp_path / "progetti"))
    await projects.setup()
    pj.configure(projects)
    t = Turn(user_id=UID, tz="Europe/Rome", user_text="disegnami il bracciale")
    tok = current_turn.set(t)
    try:
        await pj.project_create.ainvoke({"title": "Bracciale salute", "goal": "passi e battito"})
        bad = await pj.project_drawing_save.ainvoke({"project_id": 1, "kind": "collegamenti", "title": "Collegamenti",
                                                     "spec": {"components": []}})
        assert "NON salvato" in bad and (await projects.get(UID, 1))["drawings"] == []
        out = await pj.project_drawing_save.ainvoke({"project_id": 1, "kind": "collegamenti", "title": "Collegamenti",
                                                     "spec": json.dumps(SPECS["collegamenti"])})   # anche come testo
        assert "drawing_id=1" in out and "disegni/collegamenti.svg" in out and t.projects_changed
        await pj.project_drawing_save.ainvoke({"project_id": 1, "kind": "vista", "title": "Custodia",
                                               "spec": SPECS["vista"]})
        # stesso titolo = nuova versione
        await pj.project_drawing_save.ainvoke({"project_id": 1, "kind": "vista", "title": "custodia",
                                               "spec": {**SPECS["vista"], "title": "Custodia v2"}})
        p = await projects.get(UID, 1)
        assert [d["title"] for d in p["drawings"]] == ["custodia", "Collegamenti"]   # il più recente prima
        assert "Custodia v2" in p["drawings"][0]["svg"]
        assert "drawing_id=1" in pj.project_text(p)
        read = await pj.project_drawing_read.ainvoke({"drawing_id": 2})
        assert "Custodia v2" in read
        folder = next((tmp_path / "progetti" / UID).glob("1-*"))
        assert (folder / "disegni" / "collegamenti.svg").read_text().startswith("<svg")
        assert json.loads((folder / "disegni" / "collegamenti.json").read_text())["tipo"] == "collegamenti"
        assert "![Collegamenti](disegni/collegamenti.svg)" in (folder / "README.md").read_text()
        app = (await projects.app_data(UID))["projects"][0]["drawings"]
        coll = next(d for d in app if d["title"] == "Collegamenti")
        assert coll["file"] == "disegni/collegamenti.svg" and coll["svg"].startswith("<svg")
        t.user_text = "elimina il disegno della custodia"
        assert await pj.project_delete.ainvoke({"project_id": 1, "what": "drawing", "item_id": 2}) == "Eliminato."
        assert not (folder / "disegni" / "custodia.svg").exists()
    finally:
        current_turn.reset(tok)
        await store.close()


def test_design_del_prodotto_colori_e_scala():
    spec = SPECS["prodotto"]
    svg, _ = dr.render("prodotto", spec)
    # ogni variante colora la stessa vista con i suoi colori (ruoli body/strap/accent)
    for cw in spec["colorways"]:
        assert all(c.lower() in svg.lower() for c in cw["colors"].values())
    # stessa scala per tutte le viste: la cassa vista da dietro (44 mm) è più stretta del fronte (140 mm)
    import re
    scales = [float(x) for x in re.findall(r'<g transform="translate\([^)]*\) scale\(([\d.]+)\)"', svg)]
    assert len(set(scales[:3])) == 1


def test_design_del_prodotto_errori():
    _, p = dr.render("prodotto", {"views": [{"shapes": [{"type": "path", "d": "M0,0 a5,5 0 0 1 10,0"}]}]})
    assert any("M, L, C, Q, Z" in x for x in p)
    _, p = dr.render("prodotto", {"views": [{"shapes": [{"type": "rect", "x": 0, "y": 0, "w": 5, "h": 5}]}],
                                  "colorways": [{"name": "X", "colors": {"body": "rosso"}}]})
    assert any("#RRGGBB" in x for x in p)
    svg, p = dr.render("prodotto", {"views": [{"shapes": [{"type": "rect", "x": 0, "y": 0, "w": 5, "h": 5,
                                                            "color": "#123456", "finish": "boh"}]}]})
    assert p == [] and "url(#p0g0)" in svg          # finitura sconosciuta → opaca, con il suo gradiente


async def test_nuovo_design_del_prodotto_sostituisce_il_vecchio(tmp_path):
    store = await Store(str(tmp_path / "a.db")).open()
    projects = pj.Projects(store.db, ProjectFiles(tmp_path / "progetti"))
    await projects.setup()
    pj.configure(projects)
    tok = current_turn.set(Turn(user_id=UID, tz="Europe/Rome", user_text="cambia design"))
    try:
        await pj.project_create.ainvoke({"title": "Bracciale", "goal": "battito"})
        spec = SPECS["prodotto"]
        await pj.project_drawing_save.ainvoke({"project_id": 1, "kind": "prodotto", "title": "Design", "spec": spec})
        # solo i colori cambiati: salvato, ma il modello viene avvisato
        recolor = json.loads(json.dumps(spec))
        recolor["colorways"][0]["colors"]["body"] = "#123456"
        out = await pj.project_drawing_save.ainvoke({"project_id": 1, "kind": "prodotto", "title": "Design nuovo",
                                                     "spec": recolor})
        assert "IDENTICHE" in out
        # forme nuove con un altro titolo: sostituisce il design precedente (uno solo per prodotto)
        new = json.loads(json.dumps(spec))
        new["views"][0]["shapes"][0]["h"] = new["views"][0]["shapes"][0]["h"] / 2
        out = await pj.project_drawing_save.ainvoke({"project_id": 1, "kind": "prodotto", "title": "Stile capsula",
                                                     "spec": new})
        assert "IDENTICHE" not in out
        p = await projects.get(UID, 1)
        assert [(d["kind"], d["title"]) for d in p["drawings"]] == [("prodotto", "Stile capsula")]
    finally:
        current_turn.reset(tok)
        await store.close()


BAND = {"template": "bracciale", "title": "Pulse", "pod": {"length": 38, "width": 22, "thickness": 10.5},
        "strap": {"width": 24, "material": "tessuto", "clasp": "fibbia"}, "charging": "pogo",
        "stack": [{"part": "MAX30102", "mm": 1.6}, {"part": "PCB", "mm": 0.8},
                  {"part": "XIAO", "mm": 2.0, "w": 17.5, "l": 21}, {"part": "LiPo", "mm": 4.0, "w": 17, "l": 30}]}


def test_bracciale_a_capsula_quattro_viste():
    svg, problems = dr.render("prodotto", BAND)
    assert problems == []
    texts = _texts(svg)
    for name in ("Al polso", "Fronte", "Profilo", "Retro"):
        assert name in texts
    assert any("Spessore 10.5 mm" in t for t in texts) and any("nascosta" in t for t in texts)
    # capsula a vista: si può, ma va chiesto
    svg, problems = dr.render("prodotto", {**BAND, "pod": {**BAND["pod"], "hidden": False}})
    assert problems == [] and "nascosta" not in svg
    # nascosta in un cinturino più stretto della capsula: errore spiegato
    _, problems = dr.render("prodotto", {**BAND, "strap": {"width": 20}})
    assert any("cinturino" in p for p in problems)


def test_bracciale_troppo_sottile_o_componente_che_non_entra():
    thin = {**BAND, "pod": {**BAND["pod"], "thickness": 3.2}}
    _, problems = dr.render("prodotto", thin)
    assert problems and "troppo sottile" in problems[0] and "10.2" in problems[0]
    big = {**BAND, "stack": [*BAND["stack"][:3], {"part": "LiPo 503040", "mm": 5, "w": 30, "l": 40}]}
    _, problems = dr.render("prodotto", big)
    assert any("non entra" in p for p in problems)
    _, problems = dr.render("prodotto", {k: v for k, v in BAND.items() if k != "stack"})
    assert any("stack" in p for p in problems)
