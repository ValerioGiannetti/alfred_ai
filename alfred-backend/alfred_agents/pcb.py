"""Dallo schema dei collegamenti dell'Officina a un progetto KiCad: schematico, circuito stampato e documenti.

Cosa produce (cartella `pcb/` del progetto e uno zip scaricabile):
- `<nome>.kicad_sch`: lo schematico. Ogni componente è un simbolo rettangolare con i suoi pin; ogni pin ha
  un'etichetta con il nome della rete, così le connessioni sono quelle del disegno senza fili da tracciare.
- `<nome>.kicad_pcb`: la scheda con il contorno, le impronte (footprint) disposte in una prima sistemazione e le
  reti assegnate ai pad: in KiCad si vedono i collegamenti da fare (ratsnest) e si tracciano a mano o con
  l'autorouter Freerouting.
- `<nome>.kicad_pro`, `connessioni.csv` (rete → pin → pad), `LEGGIMI.md` con i passi per arrivare ai Gerber.

Impronte generate in codice (geometria standard, nomi compatibili con le librerie di KiCad):
- `header`: moduli e connettori a passo 2,54 (1 o 2 file; per i moduli tipo ESP32 "SuperMini" due file distanti
  `row_spacing_mm`), fori 1,0 mm;
- `R0805`, `C0805`, `LED0805`, `R0603`, `C0603`: componenti SMD a due pad;
- `JST-PH-2`: connettore della batteria (passo 2,0 mm).

L'ordine fisico dei pin dei moduli (`pinout`) va preso dal datasheet: se manca si usa l'ordine del disegno e il
LEGGIMI lo segnala in rosso. È un punto di partenza da verificare in KiCad (ERC e DRC), non una scheda pronta da
ordinare.
"""
from __future__ import annotations

import io
import json
import math
import uuid
import zipfile
from dataclasses import dataclass, field

from .drawings import _parse_wiring

GRID = 1.27          # griglia dello schematico (50 mil)
PITCH = 2.54


@dataclass
class Part:
    id: str
    name: str
    ref: str                      # U1, R1, J1…
    kind: str                     # header, R0805, …
    pins: list[str]               # in ordine fisico: pin i → pad i+1
    rows: int = 1
    row_spacing: float = PITCH    # distanza tra le file (mm)
    value: str = ""
    pinout_given: bool = False
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    pads: list[tuple[str, float, float]] = field(default_factory=list)   # (numero, x, y) relativi al centro


TWO_PIN = {
    "R0805": ("Resistor_SMD:R_0805_2012Metric", (1.0, 1.45), 0.95 + 0.0, "R"),
    "C0805": ("Capacitor_SMD:C_0805_2012Metric", (1.0, 1.45), 0.95, "C"),
    "LED0805": ("LED_SMD:LED_0805_2012Metric", (1.0, 1.45), 0.95, "D"),
    "R0603": ("Resistor_SMD:R_0603_1608Metric", (0.8, 0.95), 0.825, "R"),
    "C0603": ("Capacitor_SMD:C_0603_1608Metric", (0.8, 0.95), 0.825, "C"),
}


def _kind_for(comp: dict, override: dict) -> str:
    k = str(override.get("type") or "").strip()
    if k:
        return k
    name = (comp["name"] + " " + comp["id"]).lower()
    n = len(comp["pins"])
    if n == 2:
        if any(w in name for w in ("resist", " r ", "res ")) or comp["id"].lower().startswith("r"):
            return "R0805"
        if any(w in name for w in ("condens", "capac")) or comp["id"].lower().startswith("c"):
            return "C0805"
        if "led" in name:
            return "LED0805"
        if any(w in name for w in ("batter", "lipo", "jst")):
            return "JST-PH-2"
    return "header"


def _ref_prefix(kind: str, comp: dict) -> str:
    if kind in TWO_PIN:
        return TWO_PIN[kind][3]
    if kind == "JST-PH-2":
        return "J"
    return "U" if comp["role"].lower() in ("mcu", "hub", "centro") or len(comp["pins"]) > 4 else "J"


def footprint_name(p: Part) -> str:
    if p.kind in TWO_PIN:
        return TWO_PIN[p.kind][0]
    if p.kind == "JST-PH-2":
        return "Connector_JST:JST_PH_B2B-PH-K_1x02_P2.00mm_Vertical"
    if p.rows == 1:
        return f"Connector_PinHeader_2.54mm:PinHeader_1x{len(p.pins):02d}_P2.54mm_Vertical"
    if abs(p.row_spacing - PITCH) < 0.01:
        return f"Connector_PinHeader_2.54mm:PinHeader_2x{math.ceil(len(p.pins) / 2):02d}_P2.54mm_Vertical"
    return f"Alfred:Modulo_2x{math.ceil(len(p.pins) / 2)}_{p.row_spacing:g}mm"


def _layout_pads(p: Part) -> None:
    """Posizioni dei pad rispetto al centro e ingombro (con un po' di margine)."""
    n = len(p.pins)
    if p.kind in TWO_PIN:
        dx = TWO_PIN[p.kind][2]
        p.pads = [("1", -dx, 0.0), ("2", dx, 0.0)]
        p.w, p.h = 2 * dx + 2.0, 2.2
    elif p.kind == "JST-PH-2":
        p.pads = [("1", -1.0, 0.0), ("2", 1.0, 0.0)]
        p.w, p.h = 6.0, 5.0
    elif p.rows == 1:
        y0 = -(n - 1) * PITCH / 2
        p.pads = [(str(i + 1), 0.0, y0 + i * PITCH) for i in range(n)]
        p.w, p.h = 3.0, n * PITCH + 0.6
    else:
        per = math.ceil(n / 2)
        y0 = -(per - 1) * PITCH / 2
        # come i moduli e gli zoccoli DIP: pin 1 in alto a sinistra, giù a sinistra, poi su a destra
        p.pads = []
        for i in range(n):
            if i < per:
                p.pads.append((str(i + 1), -p.row_spacing / 2, y0 + i * PITCH))
            else:
                p.pads.append((str(i + 1), p.row_spacing / 2, y0 + (n - 1 - i) * PITCH))
        p.w, p.h = p.row_spacing + 3.0, per * PITCH + 0.6


def _round(p: Part) -> None:
    p.w, p.h = round(p.w, 3), round(p.h, 3)
    p.pads = [(n, round(x, 4), round(y, 4)) for n, x, y in p.pads]


def preview_svg(title: str, parts: list[Part], pad_net: dict, size: tuple[float, float]) -> str:
    """Anteprima della scheda: contorno, impronte, pad e collegamenti da tracciare (albero minimo per rete)."""
    s = 8.0                                   # px per mm
    W, H = max(size[0] * s + 40, 440), size[1] * s + 70
    pos = {}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" font-family="DejaVu Sans, sans-serif">',
           f'<rect width="{W:.0f}" height="{H:.0f}" fill="#0f1a14"/>',
           f'<text x="20" y="22" fill="#cfe8d8" font-size="13">{title} · {size[0]:g} × {size[1]:g} mm</text>',
           f'<rect x="20" y="40" width="{size[0] * s:.1f}" height="{size[1] * s:.1f}" rx="6" fill="#1d5c3a" '
           'stroke="#e8d36b" stroke-width="2"/>']
    for p in parts:
        cx, cy = 20 + p.x * s, 40 + p.y * s
        out.append(f'<rect x="{cx - p.w * s / 2:.1f}" y="{cy - p.h * s / 2:.1f}" width="{p.w * s:.1f}" '
                   f'height="{p.h * s:.1f}" fill="none" stroke="#f2f2f2" stroke-width="1" opacity=".8"/>')
        out.append(f'<text x="{cx:.1f}" y="{cy - p.h * s / 2 - 4:.1f}" fill="#f2f2f2" font-size="10" '
                   f'text-anchor="middle">{p.ref} {p.name[:18]}</text>')
        for num, px, py in p.pads:
            x, y = cx + px * s, cy + py * s
            pos[(p.ref, num)] = (x, y)
            if p.kind in TWO_PIN:
                w, h = TWO_PIN[p.kind][1]
                out.append(f'<rect x="{x - w * s / 2:.1f}" y="{y - h * s / 2:.1f}" width="{w * s:.1f}" '
                           f'height="{h * s:.1f}" rx="2" fill="#d9a441"/>')
            else:
                r = 0.85 * s if p.kind != "JST-PH-2" else 0.65 * s
                out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="#d9a441"/>'
                           f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{0.45 * s:.1f}" fill="#0f1a14"/>')
    nets: dict[str, list] = {}
    for key, net in pad_net.items():
        if key in pos:
            nets.setdefault(net, []).append(pos[key])
    for net, pts in nets.items():
        done, rest = [pts[0]], pts[1:]
        while rest:                                    # albero minimo (Prim): le linee sottili del ratsnest
            a, b = min(((a, b) for a in done for b in rest), key=lambda ab: (ab[0][0] - ab[1][0]) ** 2 + (ab[0][1] - ab[1][1]) ** 2)
            out.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="#7fd4ff" '
                       'stroke-width="1" opacity=".75"/>')
            done.append(b)
            rest.remove(b)
    out.append(f'<text x="20" y="{H - 10:.0f}" fill="#8fb39c" font-size="11">linee azzurre: collegamenti da '
               'tracciare in KiCad · pad dorati</text></svg>')
    return "".join(out)


def build_parts(comps: list[dict], parts_cfg: dict) -> tuple[list[Part], list[str]]:
    warnings, parts, counters = [], [], {}
    for c in comps:
        cfg = parts_cfg.get(c["id"]) or {}
        kind = _kind_for(c, cfg)
        if kind not in TWO_PIN and kind not in ("header", "JST-PH-2"):
            warnings.append(f"{c['id']}: impronta '{kind}' non supportata, uso un connettore a pettine")
            kind = "header"
        pinout = [str(x) for x in cfg.get("pinout") or []]
        given = bool(pinout)
        if given:
            missing = [x for x in c["pins"] if x not in pinout]
            if missing:
                warnings.append(f"{c['id']}: i pin {', '.join(missing)} del disegno non sono nel pinout: aggiunti in "
                                "fondo")
                pinout += missing
        else:
            pinout = list(c["pins"])
        if kind in TWO_PIN or kind == "JST-PH-2":
            if len(pinout) != 2:
                warnings.append(f"{c['id']}: {kind} ha 2 pin, il disegno ne usa {len(pinout)}: uso un connettore")
                kind = "header"
        rows = int(cfg.get("rows") or (2 if len(pinout) > 12 and kind == "header" else 1))
        prefix = _ref_prefix(kind, c)
        counters[prefix] = counters.get(prefix, 0) + 1
        p = Part(id=c["id"], name=c["name"], ref=f"{prefix}{counters[prefix]}", kind=kind, pins=pinout,
                 rows=max(1, min(2, rows)), row_spacing=float(cfg.get("row_spacing_mm") or PITCH),
                 value=str(cfg.get("value") or c.get("note") or c["name"])[:30], pinout_given=given)
        _layout_pads(p)
        _round(p)
        if kind == "header" and not given and len(pinout) > 2:
            warnings.append(f"{p.ref} ({c['name']}): ordine fisico dei pin NON indicato — ho usato l'ordine del "
                            "disegno; controllalo col datasheet del modulo prima di ordinare la scheda")
        parts.append(p)
    return parts, warnings


def place(parts: list[Part], board: tuple[float, float] | None, gap: float = 2.5
          ) -> tuple[tuple[float, float], list[str]]:
    """Disposizione a righe, dai pezzi grandi ai piccoli. Se il contorno è dato e non basta, avvisa."""
    warnings = []
    order = sorted(parts, key=lambda p: -(p.w * p.h))
    area = sum((p.w + gap) * (p.h + gap) for p in parts)
    W = board[0] if board else max(30.0, max(p.w for p in parts) + 2 * gap, math.sqrt(area) * 1.3)
    x = y = gap
    row_h = 0.0
    for p in order:
        if x + p.w + gap > W and x > gap:
            x, y, row_h = gap, y + row_h + gap, 0.0
        p.x, p.y = x + p.w / 2, y + p.h / 2
        x += p.w + gap
        row_h = max(row_h, p.h)
    H_needed = y + row_h + gap
    H = board[1] if board else H_needed
    if board and (H_needed > board[1] + 0.01 or max(p.w for p in parts) + 2 * gap > board[0]):
        warnings.append(f"i componenti non entrano nel contorno {board[0]}×{board[1]} mm con questa disposizione "
                        f"(servono circa {W:.0f}×{H_needed:.0f} mm): spostali a mano o usa due facce")
    return (round(W, 2), round(H, 2)), warnings


def nets_by_pad(parts: list[Part], nets: list[dict]) -> tuple[dict[tuple[str, str], str], list[str]]:
    """(ref, pad) → nome della rete."""
    by_id = {p.id: p for p in parts}
    out, warnings = {}, []
    for i, n in enumerate(nets):
        name = n["name"] or f"N{i + 1}"
        for cid, pin in n["pins"]:
            p = by_id.get(cid)
            if p is None:
                continue
            idx = p.pins.index(pin) if pin in p.pins else None
            if idx is None:
                warnings.append(f"{cid}.{pin} non trovato")
                continue
            key = (p.ref, str(idx + 1))
            if key in out and out[key] != name:
                warnings.append(f"{cid}.{pin} è in due reti ({out[key]} e {name}): cortocircuito?")
            out[key] = name
    return out, warnings


# ============================================================================ KiCad: circuito stampato

def _footprint(p: Part, nets: dict | None = None, pad_net: dict | None = None, at: tuple[float, float] = (0, 0)):
    from kiutils.footprint import DrillDefinition, Footprint, Pad
    from kiutils.items.common import Effects, Font, Position, Stroke
    from kiutils.items.fpitems import FpRect, FpText

    lib, _, entry = footprint_name(p).partition(":")
    fp = Footprint(libraryNickname=lib if nets is not None else None, entryName=entry, layer="F.Cu",
                   position=Position(*at) if nets is not None else None,
                   tstamp=str(uuid.uuid4()) if nets is not None else None)
    small = Effects(font=Font(width=1.0, height=1.0, thickness=0.15))
    fp.graphicItems += [
        FpText(type="reference", text=p.ref if nets is not None else "REF**", position=Position(0, -p.h / 2 - 1.2),
               layer="F.SilkS", effects=small),
        FpText(type="value", text=(p.value or p.name) if nets is not None else entry,
               position=Position(0, p.h / 2 + 1.2), layer="F.Fab", effects=small),
        FpRect(start=Position(-p.w / 2, -p.h / 2), end=Position(p.w / 2, p.h / 2), layer="F.CrtYd",
               stroke=Stroke(width=0.05)),
        FpRect(start=Position(-p.w / 2 + 0.2, -p.h / 2 + 0.2), end=Position(p.w / 2 - 0.2, p.h / 2 - 0.2),
               layer="F.SilkS", stroke=Stroke(width=0.12)),
    ]
    if p.kind in TWO_PIN:
        fp.attributes.type = "smd"
    else:
        fp.attributes.type = "through_hole"
    for num, px, py in p.pads:
        if p.kind in TWO_PIN:
            sz = TWO_PIN[p.kind][1]
            pad = Pad(number=num, type="smd", shape="roundrect", position=Position(px, py),
                      size=Position(sz[0], sz[1]), layers=["F.Cu", "F.Paste", "F.Mask"], roundrectRatio=0.25)
        else:
            drill = 0.75 if p.kind == "JST-PH-2" else 1.0
            size_ = (1.2, 1.75) if p.kind == "JST-PH-2" else (1.7, 1.7)
            shape = "rect" if num == "1" else ("oval" if p.kind == "JST-PH-2" else "circle")
            pad = Pad(number=num, type="thru_hole", shape=shape, position=Position(px, py),
                      size=Position(*size_), drill=DrillDefinition(diameter=drill), layers=["*.Cu", "*.Mask"])
        if nets is not None and pad_net is not None:
            pad.net = nets.get(pad_net.get((p.ref, num), ""))
        fp.pads.append(pad)
    return fp


def kicad_pcb(title: str, parts: list[Part], pad_net: dict, size: tuple[float, float]) -> str:
    from kiutils.board import Board
    from kiutils.items.common import Net, Position, TitleBlock
    from kiutils.items.gritems import GrRect

    b = Board.create_new()
    b.titleBlock = TitleBlock(title=title[:60], company="Alfred · Officina")
    names = sorted(set(pad_net.values()))
    nets = {n: Net(number=i + 1, name=n) for i, n in enumerate(names)}
    b.nets = [Net(number=0, name="")] + list(nets.values())
    ox, oy = 100.0, 100.0                 # origine sul foglio
    b.graphicItems.append(GrRect(start=Position(ox, oy), end=Position(ox + size[0], oy + size[1]),
                                 layer="Edge.Cuts", width=0.1))
    for p in parts:
        b.footprints.append(_footprint(p, nets, pad_net, (ox + p.x, oy + p.y)))
    return _to_text(b)


def footprint_library(parts: list[Part]) -> dict[str, bytes]:
    """Le impronte non standard (moduli a due file distanti) in Alfred.pretty, con la tabella delle librerie."""
    out = {}
    for p in parts:
        lib, _, entry = footprint_name(p).partition(":")
        if lib == "Alfred" and f"Alfred.pretty/{entry}.kicad_mod" not in out:
            out[f"Alfred.pretty/{entry}.kicad_mod"] = _to_text(_footprint(p)).encode()
    if out:
        out["fp-lib-table"] = ('(fp_lib_table\n  (lib (name "Alfred")(type "KiCad")(uri "${KIPRJMOD}/Alfred.pretty")'
                               '(options "")(descr "Impronte generate da Alfred"))\n)\n').encode()
    return out


def symbol_library(sch_text: str) -> dict[str, bytes]:
    """I simboli dello schematico anche come libreria Alfred.kicad_sym (niente avvisi di libreria mancante)."""
    from kiutils.schematic import Schematic
    from kiutils.symbol import SymbolLib
    import os
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".kicad_sch")
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(sch_text)
        sch = Schematic.from_file(path)
    finally:
        os.unlink(path)
    lib = SymbolLib(version="20211014", generator="alfred")
    for sym in sch.libSymbols:
        sym.libraryNickname = None
        lib.symbols.append(sym)
    return {"Alfred.kicad_sym": _to_text(lib).encode(),
            "sym-lib-table": ('(sym_lib_table\n  (lib (name "Alfred")(type "KiCad")(uri "${KIPRJMOD}/Alfred.kicad_sym")'
                              '(options "")(descr "Simboli generati da Alfred"))\n)\n').encode()}


# ============================================================================ KiCad: schematico

def _snap(v: float) -> float:
    return round(round(v / GRID) * GRID, 2)


def kicad_sch(title: str, parts: list[Part], pad_net: dict) -> str:
    from kiutils.items.common import Effects, Font, Fill, Justify, Position, Property, Stroke, TitleBlock
    from kiutils.items.schitems import (HierarchicalSheetInstance, LocalLabel, NoConnect, SchematicSymbol,
                                        SymbolInstance)
    from kiutils.items.syitems import SyRect
    from kiutils.schematic import Schematic
    from kiutils.symbol import Symbol, SymbolPin

    sch = Schematic.create_new()
    sch.uuid = str(uuid.uuid4())
    sch.titleBlock = TitleBlock(title=title[:60], company="Alfred · Officina")
    eff = Effects(font=Font(width=1.27, height=1.27))
    hidden = Effects(font=Font(width=1.27, height=1.27), hide=True)
    cols, col_w, x0, y0 = 3, 90.0, 40.0, 45.0
    col_y = [y0] * cols
    for i, p in enumerate(parts):
        n = len(p.pins)
        left = math.ceil(n / 2) if n > 2 else n
        right = n - left
        per = max(left, right, 1)
        half_w = _snap(max(7.62, max(len(x) for x in p.pins) * 1.0 + 3))
        half_h = _snap(per * PITCH / 2 + GRID)
        plen = 2.54
        lib_id = f"Alfred:{p.id}"
        unit = Symbol(entryName=p.id, unitId=1, styleId=1, libraryNickname=None)
        unit.graphicItems.append(SyRect(start=Position(-half_w, half_h), end=Position(half_w, -half_h),
                                        stroke=Stroke(width=0.254, type="default"), fill=Fill(type="background")))
        pin_points = []
        for k, pin in enumerate(p.pins):
            if k < left:
                px, py, ang = -half_w - plen, half_h - GRID - PITCH * k - GRID, 0
            else:
                j = k - left
                px, py, ang = half_w + plen, half_h - GRID - PITCH * j - GRID, 180
            py = _snap(py)
            unit.pins.append(SymbolPin(electricalType="passive", graphicalStyle="line",
                                       position=Position(px, py, ang), length=plen, name=pin, number=str(k + 1),
                                       nameEffects=eff, numberEffects=eff))
            pin_points.append((str(k + 1), px, py, ang))
        sym = Symbol(entryName=p.id, libraryNickname="Alfred", inBom=True, onBoard=True)
        sym.properties = [Property(key="Reference", value=p.ref[0], id=0, effects=eff),
                          Property(key="Value", value=p.name, id=1, effects=eff),
                          Property(key="Footprint", value=footprint_name(p), id=2, effects=hidden),
                          Property(key="Datasheet", value="", id=3, effects=hidden)]
        sym.units = [unit]
        sch.libSymbols.append(sym)

        col = i % cols
        sx, sy = _snap(x0 + col * col_w), _snap(col_y[col] + half_h + 6)
        col_y[col] = sy + half_h + 12
        su = str(uuid.uuid4())
        s = SchematicSymbol(libraryNickname="Alfred", entryName=p.id, position=Position(sx, sy, 0), unit=1,
                            inBom=True, onBoard=True, uuid=su)
        s.properties = [Property(key="Reference", value=p.ref, id=0, position=Position(sx, sy - half_h - 2.54, 0),
                                 effects=eff),
                        Property(key="Value", value=p.name, id=1, position=Position(sx, sy + half_h + 2.54, 0),
                                 effects=eff),
                        Property(key="Footprint", value=footprint_name(p), id=2, position=Position(sx, sy, 0),
                                 effects=hidden),
                        Property(key="Datasheet", value="", id=3, position=Position(sx, sy, 0), effects=hidden)]
        s.pins = {num: str(uuid.uuid4()) for num, *_ in pin_points}
        sch.schematicSymbols.append(s)
        sch.symbolInstances.append(SymbolInstance(path=f"/{su}", reference=p.ref, unit=1, value=p.name,
                                                  footprint=footprint_name(p)))
        # etichetta di rete sulla punta di ogni pin (in schematico la Y cresce verso il basso)
        for num, px, py, ang in pin_points:
            ax, ay = _snap(sx + px), _snap(sy - py)
            net = pad_net.get((p.ref, num))
            if net:
                just = Justify(horizontally="right") if ang == 0 else Justify(horizontally="left")
                sch.labels.append(LocalLabel(text=net, position=Position(ax, ay, 0 if ang == 180 else 180),
                                             effects=Effects(font=Font(width=1.27, height=1.27), justify=just),
                                             uuid=str(uuid.uuid4())))
            else:
                sch.noConnects.append(NoConnect(position=Position(ax, ay), uuid=str(uuid.uuid4())))
    sch.sheetInstances.append(HierarchicalSheetInstance(instancePath="/", page="1"))
    return _to_text(sch)


def _to_text(obj) -> str:
    import os
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".kicad")
    os.close(fd)
    try:
        obj.to_file(path)
        with open(path, encoding="utf-8") as f:
            return f.read()
    finally:
        os.unlink(path)


def kicad_pro(name: str) -> str:
    return json.dumps({"meta": {"filename": f"{name}.kicad_pro", "version": 1},
                       "board": {"design_settings": {"rules": {"min_clearance": 0.2, "min_track_width": 0.2,
                                                               "min_via_diameter": 0.6, "min_through_hole_diameter": 0.3}}},
                       "sheets": [], "boards": []}, indent=2)


# ============================================================================ insieme

def generate(spec: dict, title: str, name: str, parts_cfg: dict | None = None,
             board: tuple[float, float] | None = None) -> tuple[dict[str, bytes], dict]:
    """Ritorna ({nome file: contenuto}, riepilogo). Solleva ValueError se lo schema non è valido."""
    comps, nets, problems = _parse_wiring(spec)
    if problems:
        raise ValueError("; ".join(problems))
    parts, warn = build_parts(comps, {str(k): v for k, v in (parts_cfg or {}).items() if isinstance(v, dict)})
    pad_net, w2 = nets_by_pad(parts, nets)
    size, w3 = place(parts, board)
    warnings = warn + w2 + w3
    used = {n for n in pad_net.values()}
    single = [n for n in used if sum(1 for v in pad_net.values() if v == n) < 2]
    for n in single:
        warnings.append(f"la rete {n} tocca un solo pad: manca un collegamento?")
    sch = kicad_sch(title, parts, pad_net)
    files = {
        "anteprima.svg": preview_svg(title, parts, pad_net, size).encode(),
        f"{name}.kicad_pcb": kicad_pcb(title, parts, pad_net, size).encode(),
        f"{name}.kicad_sch": sch.encode(),
        f"{name}.kicad_pro": kicad_pro(name).encode(),
        **footprint_library(parts), **symbol_library(sch),
    }
    import csv
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(["rete", "riferimento", "componente", "pin", "pad"])
    by_ref = {p.ref: p for p in parts}
    for (ref, pad), net in sorted(pad_net.items(), key=lambda x: (x[1], x[0])):
        p = by_ref[ref]
        w.writerow([net, ref, p.name, p.pins[int(pad) - 1], pad])
    files["connessioni.csv"] = out.getvalue().encode()
    summary = {"size_mm": size, "parts": [{"ref": p.ref, "id": p.id, "name": p.name, "footprint": footprint_name(p),
                                           "pins": len(p.pins), "pinout_given": p.pinout_given} for p in parts],
               "nets": sorted(used), "warnings": warnings}
    files["LEGGIMI.md"] = readme(title, name, summary).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for fn, data in files.items():
            z.writestr(f"{name}/{fn}", data)
    files["pcb.zip"] = buf.getvalue()
    return files, summary


def readme(title: str, name: str, s: dict) -> str:
    parts = "\n".join(f"| {p['ref']} | {p['name']} | `{p['footprint']}` | {p['pins']} | "
                      f"{'sì' if p['pinout_given'] else '**da verificare**'} |" for p in s["parts"])
    warn = "\n".join(f"- ⚠️ {w}" for w in s["warnings"]) or "- nessuno"
    return f"""# {title} — circuito stampato (KiCad)

Generato da Alfred dallo schema dei collegamenti. Scheda {s['size_mm'][0]} × {s['size_mm'][1]} mm, {len(s['parts'])}
componenti, {len(s['nets'])} reti.

| Rif. | Componente | Impronta | Pin | Ordine dei pin dal datasheet |
|---|---|---|---|---|
{parts}

## Da controllare

{warn}

## Passi in KiCad (8 o successivo)

1. Apri `{name}.kicad_pro`. Lo schematico ha un simbolo per componente: le connessioni sono date dalle
   **etichette** sui pin (stesso nome = stessa rete). Esegui **Ispeziona → Controllo regole elettriche (ERC)**.
2. Se cambi lo schematico: **Strumenti → Aggiorna PCB dallo schematico** (F8).
3. Nel PCB le impronte sono già sulla scheda con i collegamenti da fare (linee sottili). Sistemale (tasto M per
   spostare, R per ruotare), poi traccia le piste: a mano, oppure con il plugin **Freerouting**.
4. Piano di massa: **Aggiungi zona riempita** sul lato B.Cu collegata a GND.
5. **Ispeziona → Controllo regole di progettazione (DRC)** fino a zero errori.
6. **File → Fabbricazione → Gerber** e **file di foratura**: lo zip va a JLCPCB, PCBWay o simili.

Le impronte dei moduli sono pettini a passo 2,54: il modulo si salda sopra (o su pin femmina). Prima di ordinare,
stampa il PCB in scala 1:1 su carta e appoggiaci sopra i moduli veri per controllare passi e distanze.
"""


# ============================================================================ tool dell'Officina

from langchain_core.tools import tool  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402


class PartCfg(BaseModel):
    type: str | None = Field(default=None, description="header (moduli, connettori a passo 2,54), R0805, C0805, "
                                                       "LED0805, R0603, C0603, JST-PH-2 (batteria). Vuoto: automatico")
    pinout: list[str] | None = Field(default=None, description="ordine FISICO dei pin come nel datasheet del "
                                                               "modulo (pin 1, 2, 3…); per i moduli a due file: prima "
                                                               "la fila sinistra dall'alto, poi la destra dal basso")
    rows: int | None = Field(default=None, description="1 o 2 file di pin")
    row_spacing_mm: float | None = Field(default=None, description="distanza tra le due file (es. 15,24 per "
                                                                   "molti moduli ESP32)")
    value: str | None = Field(default=None, description="valore da stampare (10k, 100nF…)")


class PcbInput(BaseModel):
    project_id: int
    drawing_id: int | None = Field(default=None, description="schema dei collegamenti da usare (vuoto: il più "
                                                             "recente del progetto)")
    name: str = Field(default="scheda", description="nome breve del circuito stampato")
    parts: dict[str, PartCfg] = Field(default_factory=dict, description="per id del componente del disegno: "
                                                                        "impronta e pinout fisico")
    board_w_mm: float | None = Field(default=None, ge=10, le=300, description="larghezza della scheda (vuoto: "
                                                                               "la sceglie Alfred)")
    board_h_mm: float | None = Field(default=None, ge=10, le=300)


@tool(args_schema=PcbInput)
async def project_pcb(project_id: int, drawing_id: int | None = None, name: str = "scheda",
                      parts: dict | None = None, board_w_mm: float | None = None,
                      board_h_mm: float | None = None) -> str:
    """Circuito stampato (progetto KiCad) dallo schema dei collegamenti: schematico con le reti, scheda con
    contorno, impronte e collegamenti da tracciare, libreria delle impronte, connessioni CSV, LEGGIMI con i passi
    fino ai Gerber. Indica per ogni modulo il pinout FISICO dal datasheet: se manca, la scheda va verificata."""
    import asyncio

    from . import projects as pj
    from .project_files import slug
    from .tools import _turn
    if pj._projects is None:
        return "Officina non disponibile."
    uid = _turn().user_id
    p = await pj._projects.get(uid, project_id)
    if p is None:
        return "Progetto non trovato."
    wirings = [d for d in p.get("drawings", []) if d["kind"] == "collegamenti"]
    d = next((x for x in wirings if x["id"] == drawing_id), None) if drawing_id else (wirings[0] if wirings else None)
    if d is None:
        return ("Serve prima lo schema dei collegamenti (project_drawing kind=collegamenti): il circuito stampato "
                "nasce da quello.")
    spec = json.loads(d["spec"]) if isinstance(d["spec"], str) else dict(d["spec"])
    cfg = {k: (v.model_dump(exclude_none=True) if hasattr(v, "model_dump") else dict(v))
           for k, v in (parts or {}).items()}
    board = (board_w_mm, board_h_mm) if board_w_mm and board_h_mm else None
    name = slug(name, "scheda")[:30]
    title = f"{p['title']} — {d['title']}"[:80]
    try:
        files, summary = await asyncio.to_thread(generate, spec, title, name, cfg, board)
    except ValueError as e:
        return f"Schema dei collegamenti non valido per il PCB: {e}"
    bid, version = await pj._projects.save_pcb(uid, project_id, name, title, summary, files["pcb.zip"])
    pj._changed()
    lines = [f"Circuito stampato «{name}» salvato (versione {version}, id {bid}): scheda {summary['size_mm'][0]} × "
             f"{summary['size_mm'][1]} mm, {len(summary['parts'])} componenti, {len(summary['nets'])} reti.",
             "Componenti: " + "; ".join(f"{x['ref']} {x['name']} → {x['footprint']}" for x in summary["parts"]),
             f"File nella cartella pcb/{name}/ del progetto (progetto KiCad completo) e scaricabili dall'app "
             "(Progetti → Circuito stampato)."]
    if summary["warnings"]:
        lines.append("DA VERIFICARE: " + " | ".join(summary["warnings"]))
    lines.append("Non è una scheda pronta da ordinare: in KiCad vanno tracciate le piste, poi ERC e DRC.")
    return "\n".join(lines)
