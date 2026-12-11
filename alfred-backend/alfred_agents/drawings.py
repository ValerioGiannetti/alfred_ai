"""Disegni dei progetti dell'Officina, in SVG.

Il modello non disegna a mano libera (le coordinate inventate vengono storte): descrive il progetto in JSON e qui
il codice lo impagina. Tre tipi, che coprono qualunque progetto:

- ``collegamenti``: schema elettrico pin per pin (componenti + reti). Il componente con più collegamenti (di solito
  il microcontrollore) sta al centro, gli altri ai lati; alimentazione e massa diventano etichette, non fili.
- ``blocchi``: schema a blocchi (cosa parla con cosa: bracciale → telefono → server), a colonne da sinistra a destra.
- ``vista``: disegno tecnico quotato (custodia, mobile, staffa, pianta di una stanza): forme in mm e quote.
- ``prodotto``: il design del prodotto, come lo vedrebbe chi lo compra: viste colorate con materiali e finiture
  (opaco, lucido, metallo, vetro, schermo), le varianti di colore, materiali e caratteristiche. Una scheda di
  design, non un disegno tecnico.

``render(kind, spec)`` → (svg, problemi). Con problemi non vuoti il disegno non si salva e il modello corregge.
Solo attributi SVG semplici (niente CSS, niente marker): così lo disegnano anche l'app (AndroidSVG) e i browser.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from xml.sax.saxutils import escape

KINDS = ("collegamenti", "blocchi", "vista", "prodotto")

FONT = 'font-family="DejaVu Sans, Roboto, Arial, sans-serif"'
INK = "#2b2b2b"
MUTED = "#7a716a"
ORANGE = "#e8772e"
PAPER = "#ffffff"
WIRE = {"data": "#1f6fd1", "signal": "#1f6fd1", "analog": "#2e9b57", "power": "#d33b2c", "gnd": "#3a3a3a",
        "pwm": "#8a4fd0"}
TYPE_LABEL = {"data": "dati", "signal": "segnale", "analog": "analogico", "power": "alimentazione", "gnd": "massa",
              "pwm": "PWM"}
POWER_NAME = re.compile(r"^(?:\+?\d+(?:[.,]\d+)?V\d*|3V3|5V|VCC|VDD|VIN|VBAT|VBUS|BAT\+?|V\+|VSYS|VOUT|VSS\+)$", re.I)
GND_NAME = re.compile(r"^(?:GND|VSS|0V|BAT-|V-|MASSA|AGND|DGND|PGND)$", re.I)

MAX_COMPONENTS = 16
MAX_NETS = 60
MAX_BLOCKS = 24
MAX_VIEWS = 6
MAX_SHAPES = 200


def _t(s) -> str:
    return escape(str(s if s is not None else ""), {'"': "&quot;"})


def text_w(s: str, size: float = 12) -> float:
    """Larghezza approssimata del testo (non c'è un motore di font qui): 0,6 em per carattere."""
    return len(str(s)) * size * 0.6


def _num(v, name: str, problems: list[str]) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        problems.append(f"{name}: '{v}' non è un numero")
        return 0.0
    if not math.isfinite(f) or abs(f) > 100_000:
        problems.append(f"{name}: {v} fuori scala")
        return 0.0
    return f


def _fmt(v: float) -> str:
    return (f"{v:.1f}".rstrip("0").rstrip(".")).replace(".", ",")


def _wrap(text: str, width: int) -> list[str]:
    words, lines, cur = str(text or "").split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


class Svg:
    def __init__(self):
        self.items: list[str] = []

    def add(self, s: str) -> None:
        self.items.append(s)

    def rect(self, x, y, w, h, fill="none", stroke=INK, sw=1.5, r=0, dash=None) -> None:
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="{max(h, 0):.1f}" rx="{r:.1f}" '
                 f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')

    def line(self, x1, y1, x2, y2, stroke=INK, sw=1.5, dash=None) -> None:
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" '
                 f'stroke-width="{sw}"{d}/>')

    def poly(self, pts, stroke=INK, sw=1.5, fill="none", closed=False, dash=None) -> None:
        tag = "polygon" if closed else "polyline"
        d = f' stroke-dasharray="{dash}"' if dash else ""
        p = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        self.add(f'<{tag} points="{p}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" '
                 f'stroke-linejoin="round"{d}/>')

    def circle(self, cx, cy, r, fill="none", stroke=INK, sw=1.5, dash=None) -> None:
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}" stroke="{stroke}" '
                 f'stroke-width="{sw}"{d}/>')

    def path(self, d, stroke=INK, sw=1.5, fill="none", dash=None) -> None:
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{da}/>')

    def text(self, x, y, s, size=12, fill=INK, anchor="start", weight="normal", rotate=None) -> None:
        rot = f' transform="rotate({rotate:.1f} {x:.1f} {y:.1f})"' if rotate else ""
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
                 f'font-weight="{weight}" {FONT}{rot}>{_t(s)}</text>')

    def arrow(self, x, y, angle, color=INK, size=8) -> None:
        """Punta di freccia in (x, y) che guarda verso `angle` (radianti)."""
        a1, a2 = angle + math.pi - 0.4, angle + math.pi + 0.4
        self.poly([(x, y), (x + size * math.cos(a1), y + size * math.sin(a1)),
                   (x + size * math.cos(a2), y + size * math.sin(a2))], stroke=color, sw=1, fill=color, closed=True)

    def doc(self, w: float, h: float, title: str, subtitle: str = "") -> str:
        head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" '
                f'viewBox="0 0 {w:.0f} {h:.0f}">',
                f'<rect x="0" y="0" width="{w:.0f}" height="{h:.0f}" fill="{PAPER}"/>',
                f'<text x="24" y="34" font-size="20" font-weight="bold" fill="{INK}" {FONT}>{_t(title)}</text>']
        if subtitle:
            head.append(f'<text x="24" y="54" font-size="12" fill="{MUTED}" {FONT}>{_t(subtitle)}</text>')
        head.append(f'<rect x="0" y="0" width="{w:.0f}" height="4" fill="{ORANGE}"/>')
        foot = f'<text x="{w - 16:.0f}" y="{h - 10:.0f}" font-size="10" fill="{MUTED}" text-anchor="end" ' \
               f'{FONT}>Alfred · Officina</text>'
        return "\n".join([*head, *self.items, foot, "</svg>"])


def _notes(svg: Svg, notes, x: float, y: float, width: float) -> float:
    """Note in fondo al disegno; ritorna la y dopo l'ultima riga."""
    lines = []
    for n in (notes or [])[:12]:
        for i, ln in enumerate(_wrap(str(n), max(30, int(width / 7)))):
            lines.append(("• " if i == 0 else "  ") + ln)
    if not lines:
        return y
    svg.text(x, y + 14, "Note", size=13, weight="bold")
    for i, ln in enumerate(lines):
        svg.text(x, y + 32 + i * 16, ln, size=12, fill=INK)
    return y + 32 + len(lines) * 16


# ====================================================================== collegamenti
def _net_type(net: dict) -> str:
    t = str(net.get("type") or "").lower()
    name = str(net.get("name") or "").strip()
    if t in WIRE:
        return t
    if GND_NAME.match(name):
        return "gnd"
    if POWER_NAME.match(name):
        return "power"
    return "data"


def _parse_wiring(spec: dict) -> tuple[list[dict], list[dict], list[str]]:
    problems: list[str] = []
    comps_in = spec.get("components") or []
    if not isinstance(comps_in, list) or not comps_in:
        return [], [], ["servono i componenti: components = [{id, name}]"]
    comps, seen = [], set()
    for c in comps_in[:MAX_COMPONENTS]:
        if not isinstance(c, dict) or not str(c.get("id") or "").strip():
            problems.append(f"componente senza id: {c}")
            continue
        cid = str(c["id"]).strip()
        if cid in seen:
            problems.append(f"id ripetuto: {cid}")
            continue
        seen.add(cid)
        comps.append({"id": cid, "name": str(c.get("name") or cid)[:40], "note": str(c.get("note") or "")[:50],
                      "role": str(c.get("role") or ""), "pins": [str(p)[:22] for p in c.get("pins") or []]})
    if len(comps_in) > MAX_COMPONENTS:
        problems.append(f"troppi componenti (massimo {MAX_COMPONENTS}): dividi in due disegni")
    by_id = {c["id"]: c for c in comps}
    nets = []
    for i, n in enumerate((spec.get("nets") or [])[:MAX_NETS]):
        if not isinstance(n, dict):
            problems.append(f"rete {i + 1} non valida")
            continue
        pins = []
        for ref in n.get("pins") or []:
            cid, dot, pin = str(ref).partition(".")
            if not dot or not pin.strip():
                problems.append(f"pin '{ref}' non valido: scrivi 'componente.PIN' (es. 'mcu.GPIO8')")
            elif cid not in by_id:
                problems.append(f"pin '{ref}': il componente '{cid}' non c'è in components")
            else:
                pin = pin.strip()[:22]
                if pin not in by_id[cid]["pins"]:
                    by_id[cid]["pins"].append(pin)
                pins.append((cid, pin))
        if len(pins) < 2 and _net_type(n) not in ("power", "gnd"):
            problems.append(f"la rete '{n.get('name') or i + 1}' collega meno di due pin")
            continue
        if pins:
            nets.append({"name": str(n.get("name") or "")[:24], "type": _net_type(n), "pins": pins,
                         "label": str(n.get("label") or "")[:30]})
    if not nets:
        problems.append("servono le reti: nets = [{name, pins: ['mcu.GPIO8', 'imu.SDA']}]")
    return comps, nets, problems


def render_wiring(spec: dict) -> tuple[str, list[str]]:
    comps, nets, problems = _parse_wiring(spec)
    if problems:
        return "", problems
    wire_nets = [n for n in nets if n["type"] not in ("power", "gnd")]
    tag_nets = [n for n in nets if n["type"] in ("power", "gnd")]
    degree = defaultdict(int)
    for n in nets:
        for cid, _ in n["pins"]:
            degree[cid] += 1
    hub = next((c for c in comps if c["role"].lower() in ("mcu", "hub", "centro")), None) or \
        max(comps, key=lambda c: (degree[c["id"]], -comps.index(c)))

    ROW, HEAD, STUB, GAP = 20, 40, 16, 26
    net_of = {}
    for n in sorted(nets, key=lambda n: n["type"] not in ("power", "gnd")):   # i fili contano più delle etichette
        for p in n["pins"]:
            net_of[p] = n

    # lato di ogni componente: chi condivide un filo (es. due sensori sullo stesso I2C) sta dalla stessa parte,
    # così i fili non scavalcano il centro; per il resto si bilanciano le altezze
    wired = defaultdict(set)
    for n in nets:
        if n["type"] not in ("power", "gnd"):
            for cid, _ in n["pins"]:
                wired[cid].add(id(n))
    left, right, hl, hr = [], [], 0.0, 0.0
    for c in comps:
        if c is hub:
            continue
        h = HEAD + max(1, len(c["pins"])) * ROW + 10
        sl = sum(len(wired[c["id"]] & wired[o["id"]]) for o in left)
        sr = sum(len(wired[c["id"]] & wired[o["id"]]) for o in right)
        go_left = (sl > sr and hl <= hr + 320) or (sr > sl and hr > hl + 320) or (sl == sr and hl <= hr)
        if go_left:
            left.append(c)
            hl += h + GAP
        else:
            right.append(c)
            hr += h + GAP

    def box_w(c) -> float:
        pin_w = max((text_w(p, 11) for p in c["pins"]), default=0)
        return max(150.0, text_w(c["name"], 13) + 24, text_w(c["note"], 10) + 24, pin_w * 2 + 30)

    side_of = {c["id"]: "L" for c in left} | {c["id"]: "R" for c in right}
    # pin del centro: dal lato dove stanno quasi tutti i componenti a cui va il filo
    hub_side: dict[str, str] = {}
    for p in hub["pins"]:
        n = net_of.get((hub["id"], p))
        others = [side_of[c] for c, _ in n["pins"] if c != hub["id"]] if n and n["type"] not in ("power", "gnd") \
            else []
        nl, nr = others.count("L"), others.count("R")
        hub_side[p] = "L" if nl > nr else "R" if nr > nl else ""
    for p in [p for p in hub["pins"] if not hub_side[p]]:   # alimentazione/massa e pareggi: dal lato più corto
        nl = sum(1 for v in hub_side.values() if v == "L")
        nr = sum(1 for v in hub_side.values() if v == "R")
        hub_side[p] = "L" if nl <= nr else "R"

    def face(p) -> str:
        """Canale verso cui guarda il pin: L = tra la colonna sinistra e il centro, R = a destra."""
        return hub_side[p[1]] if p[0] == hub["id"] else side_of[p[0]]

    edges = []
    for n in wire_nets:
        pins = n["pins"]
        hp = [p for p in pins if p[0] == hub["id"]]
        if hp:
            edges += [(hp[0], p, n) for p in pins if p != hp[0]]
        else:
            edges += [(a, b, n) for a, b in zip(pins, pins[1:])]
    cross = [e for e in edges if face(e[0]) != face(e[1])]
    n_l = sum(1 for a, b, _ in edges if "L" in (face(a), face(b)))
    n_r = sum(1 for a, b, _ in edges if "R" in (face(a), face(b)))

    TAG, TRK = 58.0, 11.0
    top = 90.0 + len(cross) * 9
    pos: dict[tuple[str, str], tuple[float, float]] = {}    # punta di ogni pin
    boxes = []
    lw = max((box_w(c) for c in left), default=0)
    rw = max((box_w(c) for c in right), default=0)
    hw = box_w(hub) + 20

    def stack(col, x, side):
        y = top
        for c in col:
            h = HEAD + max(1, len(c["pins"])) * ROW + 10
            w = lw if side == "L" else rw
            boxes.append((c, x, y, w, h, side))
            for i, p in enumerate(c["pins"]):
                py = y + HEAD + i * ROW + ROW / 2
                pos[(c["id"], p)] = (x + w + STUB, py) if side == "L" else (x - STUB, py)
            y += h + GAP

    xl = 24.0
    stack(left, xl, "L")
    ch_l = (TAG if left else 0) + n_l * TRK + 30 + TAG
    ch_r = (TAG if right else 0) + n_r * TRK + 30 + TAG
    hub_x = (xl + lw + STUB + ch_l) if left else 40.0 + ch_l
    rx = hub_x + hw + STUB + ch_r            # punta dei pin della colonna destra
    stack(right, rx + STUB, "R")

    def mean_y(p):
        n = net_of.get((hub["id"], p))
        ys = [pos[q][1] for q in (n["pins"] if n else []) if q in pos and q[0] != hub["id"]]
        return sum(ys) / len(ys) if ys and n["type"] not in ("power", "gnd") else 10_000 + hub["pins"].index(p)

    hub_l = sorted([p for p in hub["pins"] if hub_side[p] == "L"], key=mean_y)
    hub_r = sorted([p for p in hub["pins"] if hub_side[p] == "R"], key=mean_y)
    hub_h = HEAD + max(len(hub_l), len(hub_r), 1) * ROW + 10
    col_h = max((b[2] + b[4] for b in boxes), default=top + hub_h) - top
    hub_y = top + max(0.0, (col_h - hub_h) / 2)
    boxes.append((hub, hub_x, hub_y, hw, hub_h, "C"))
    for i, p in enumerate(hub_l):
        pos[(hub["id"], p)] = (hub_x - STUB, hub_y + HEAD + i * ROW + ROW / 2)
    for i, p in enumerate(hub_r):
        pos[(hub["id"], p)] = (hub_x + hw + STUB, hub_y + HEAD + i * ROW + ROW / 2)

    width = max((rx + STUB + rw) if right else (hub_x + hw + STUB + ch_r), 640.0) + 24
    bottom = max(b[2] + b[4] for b in boxes)
    svg = Svg()

    # scatole
    for c, x, y, w, h, side in boxes:
        hub_box = side == "C"
        svg.rect(x, y, w, h, fill="#fff4ea" if hub_box else "#f6f7f9", stroke=ORANGE if hub_box else INK,
                 sw=2 if hub_box else 1.5, r=8)
        svg.text(x + w / 2, y + 18, c["name"], size=13, weight="bold", anchor="middle")
        if c["note"]:
            svg.text(x + w / 2, y + 32, c["note"], size=10, fill=MUTED, anchor="middle")
        for p in c["pins"]:
            px, py = pos[(c["id"], p)]
            on_right = px > x + w / 2
            edge = x + w if on_right else x
            svg.line(edge, py, px, py, stroke=INK, sw=1.5)
            svg.circle(px, py, 2.2, fill=INK, stroke=INK, sw=1)
            svg.text(edge - 6 if on_right else edge + 6, py + 4, p, size=11, anchor="end" if on_right else "start")

    # fili: ognuno con la sua corsia verticale nel canale; tra lati opposti passano sopra il centro
    def track(side: str, k: int) -> float:
        if side == "L":
            return (xl + lw + STUB + TAG + 15 + k * TRK) if left else (hub_x - STUB - TAG - 15 - k * TRK)
        return rx - TAG - 15 - k * TRK

    tagged = {p for n in tag_nets for p in n["pins"]}
    deg = defaultdict(int)
    for a, b, _ in edges:
        deg[a] += 1
        deg[b] += 1
    k = {"L": 0, "R": 0}
    k_top = 0
    labelled = set()
    for a, b, n in edges:
        color = WIRE[n["type"]]
        (ax, ay), (bx, by) = pos[a], pos[b]
        fa, fb = face(a), face(b)
        if fa == fb:
            tx = track(fa, k[fa])
            k[fa] += 1
            pts = [(ax, ay), (tx, ay), (tx, by), (bx, by)]
        else:
            (lp, lq), (rp, rq) = ((ax, ay), (bx, by)) if fa == "L" else ((bx, by), (ax, ay))
            tl, tr = track("L", k["L"]), track("R", k["R"])
            k["L"] += 1
            k["R"] += 1
            yy = top - 16 - k_top * 9
            k_top += 1
            pts = [(lp, lq), (tl, lq), (tl, yy), (tr, yy), (tr, rq), (rp, rq)]
        svg.poly(pts, stroke=color, sw=2)
        for p, (x, y) in ((a, (ax, ay)), (b, (bx, by))):
            if deg[p] > 1:
                svg.circle(x, y, 3.5, fill=color, stroke=color, sw=1)
        # nome della rete vicino al pin del componente laterale (non sul centro, dove si affollano)
        lab = n["label"] or n["name"]
        end = b if b[0] != hub["id"] else a
        if lab and (lab, end) not in labelled:
            labelled.add((lab, end))
            sx, sy = pos[end]
            out = 1 if face(end) == "L" else -1
            shift = 8 + (TAG if end in tagged else 0)
            svg.text(sx + out * shift, sy - 4, lab, size=9.5, fill=color, anchor="start" if out > 0 else "end")

    # alimentazione e massa: etichette sul pin (sopra i fili)
    for n in tag_nets:
        color = WIRE[n["type"]]
        for p in n["pins"]:
            px, py = pos[p]
            out = 1 if face(p) == "L" and p[0] != hub["id"] else -1 if p[0] != hub["id"] else \
                (-1 if hub_side[p[1]] == "L" else 1)
            tw = max(30.0, text_w(n["name"], 10) + 12)
            x0 = px + 6 if out > 0 else px - 6 - tw
            svg.line(px, py, x0 if out > 0 else x0 + tw, py, stroke=color, sw=1.5)
            svg.rect(x0, py - 8, tw, 16, fill="#ececec" if n["type"] == "gnd" else "#fdecea", stroke=color, sw=1,
                     r=3)
            svg.text(x0 + tw / 2, py + 4, n["name"], size=10, fill=color, anchor="middle", weight="bold")

    # legenda
    y = bottom + 30
    types = []
    for n in nets:
        if n["type"] not in types:
            types.append(n["type"])
    x = 24.0
    for t in types:
        svg.line(x, y, x + 22, y, stroke=WIRE[t], sw=3)
        svg.text(x + 28, y + 4, TYPE_LABEL[t], size=11, fill=INK)
        x += 40 + text_w(TYPE_LABEL[t], 11)
    y = _notes(svg, spec.get("notes"), 24, y + 14, width - 48)
    title = str(spec.get("title") or "Schema dei collegamenti")
    sub = "Schema dei collegamenti · i fili colorati sono collegamenti diretti; " \
          "le etichette rosse e grigie sono alimentazione e massa in comune"
    return svg.doc(width, y + 34, title, sub), []


# ====================================================================== blocchi
def render_blocks(spec: dict) -> tuple[str, list[str]]:
    problems: list[str] = []
    blocks, ids = [], set()
    for b in (spec.get("blocks") or [])[:MAX_BLOCKS]:
        if not isinstance(b, dict) or not str(b.get("id") or "").strip():
            problems.append(f"blocco senza id: {b}")
            continue
        bid = str(b["id"]).strip()
        if bid in ids:
            problems.append(f"id ripetuto: {bid}")
            continue
        ids.add(bid)
        blocks.append({"id": bid, "label": str(b.get("label") or bid)[:40], "detail": str(b.get("detail") or "")[:120],
                       "group": str(b.get("group") or "")[:30]})
    if not blocks:
        problems.append("servono i blocchi: blocks = [{id, label, detail?, group?}]")
    links = []
    for ln in (spec.get("links") or [])[:80]:
        if not isinstance(ln, dict):
            continue
        a, b = str(ln.get("from") or ""), str(ln.get("to") or "")
        if a not in ids or b not in ids:
            problems.append(f"collegamento {a} → {b}: blocco inesistente")
            continue
        links.append({"from": a, "to": b, "label": str(ln.get("label") or "")[:30],
                      "both": bool(ln.get("both") or ln.get("bidirectional"))})
    if problems:
        return "", problems

    # colonne: percorso più lungo, ignorando i ritorni (cicli)
    succ = defaultdict(list)
    for ln in links:
        if ln["from"] != ln["to"]:
            succ[ln["from"]].append(ln["to"])
    layer = {b["id"]: 0 for b in blocks}
    order = [b["id"] for b in blocks]
    state: dict[str, int] = {}
    back = set()

    def dfs(u):
        state[u] = 1
        for v in succ[u]:
            if state.get(v) == 1:
                back.add((u, v))
            elif state.get(v) is None:
                dfs(v)
        state[u] = 2

    for u in order:
        if u not in state:
            dfs(u)
    for _ in range(len(blocks)):
        changed = False
        for ln in links:
            u, v = ln["from"], ln["to"]
            if u != v and (u, v) not in back and layer[v] < layer[u] + 1:
                layer[v] = layer[u] + 1
                changed = True
        if not changed:
            break
    cols = defaultdict(list)
    for bid in order:
        cols[layer[bid]].append(bid)
    # ordine nella colonna: vicino ai predecessori (baricentro)
    rank: dict[str, float] = {}
    pred = defaultdict(list)
    for ln in links:
        pred[ln["to"]].append(ln["from"])
    for li in sorted(cols):
        if li > 0:
            cols[li].sort(key=lambda b: (sum(rank.get(p, 0) for p in pred[b]) / len(pred[b])) if pred[b] else 999)
        for i, b in enumerate(cols[li]):
            rank[b] = i

    BW, COLGAP, ROWGAP = 190.0, 110.0, 34.0
    info = {b["id"]: b for b in blocks}
    lines = {b["id"]: _wrap(b["detail"], 28)[:3] for b in blocks}
    height = {bid: 44 + 15 * len(lines[bid]) for bid in info}
    col_h = {li: sum(height[b] for b in bs) + ROWGAP * (len(bs) - 1) for li, bs in cols.items()}
    max_h = max(col_h.values())
    top = 100.0
    place = {}
    for li, bs in cols.items():
        y = top + (max_h - col_h[li]) / 2
        for b in bs:
            place[b] = (40 + li * (BW + COLGAP), y, BW, height[b])
            y += height[b] + ROWGAP
    width = 40 + (max(cols) + 1) * (BW + COLGAP) - COLGAP + 40
    width = max(width, 600.0)
    svg = Svg()

    # gruppi (es. "Bracciale", "Telefono", "Server") come riquadri tratteggiati
    groups = defaultdict(list)
    for b in blocks:
        if b["group"]:
            groups[b["group"]].append(b["id"])
    palette = ["#fff4ea", "#eef4fb", "#eef8f1", "#f6effa", "#fbf8e9"]
    for i, (g, bs) in enumerate(groups.items()):
        x0 = min(place[b][0] for b in bs) - 16
        y0 = min(place[b][1] for b in bs) - 30
        x1 = max(place[b][0] + place[b][2] for b in bs) + 16
        y1 = max(place[b][1] + place[b][3] for b in bs) + 14
        svg.rect(x0, y0, x1 - x0, y1 - y0, fill=palette[i % len(palette)], stroke=MUTED, sw=1, r=12, dash="6 4")
        svg.text(x0 + 10, y0 + 18, g, size=12, fill=MUTED, weight="bold")

    bottom_lane = top + max_h + 30
    for k, ln in enumerate(links):
        x, y, w, h = place[ln["from"]]
        X, Y, W, H = place[ln["to"]]
        color = INK
        if ln["from"] == ln["to"]:
            continue
        if layer[ln["to"]] > layer[ln["from"]]:
            sx, sy, ex, ey = x + w, y + h / 2, X, Y + H / 2
            dx = (ex - sx) / 2
            svg.path(f"M{sx:.1f},{sy:.1f} C{sx + dx:.1f},{sy:.1f} {ex - dx:.1f},{ey:.1f} {ex:.1f},{ey:.1f}",
                     stroke=color, sw=1.8)
            svg.arrow(ex, ey, 0, color)
            if ln["both"]:
                svg.arrow(sx, sy, math.pi, color)
            mx, my = (sx + ex) / 2, (sy + ey) / 2
        else:   # ritorno o stessa colonna: passa sotto
            sx, sy, ex, ey = x + w / 2, y + h, X + W / 2, Y + H
            lane = bottom_lane + (k % 4) * 14
            svg.path(f"M{sx:.1f},{sy:.1f} C{sx:.1f},{lane:.1f} {ex:.1f},{lane:.1f} {ex:.1f},{ey:.1f}",
                     stroke=color, sw=1.5, dash="5 4")
            svg.arrow(ex, ey, -math.pi / 2, color)
            mx, my = (sx + ex) / 2, lane - 10
            bottom_lane = max(bottom_lane, lane)
        if ln["label"]:
            tw = text_w(ln["label"], 10) + 10
            svg.rect(mx - tw / 2, my - 10, tw, 16, fill=PAPER, stroke="none", sw=0, r=3)
            svg.text(mx, my + 2, ln["label"], size=10, fill=MUTED, anchor="middle")

    for bid, (x, y, w, h) in place.items():
        b = info[bid]
        svg.rect(x, y, w, h, fill=PAPER, stroke=ORANGE, sw=2, r=10)
        svg.text(x + w / 2, y + 24, b["label"], size=13, weight="bold", anchor="middle")
        for i, ln in enumerate(lines[bid]):
            svg.text(x + w / 2, y + 42 + i * 15, ln, size=10.5, fill=MUTED, anchor="middle")

    y = _notes(svg, spec.get("notes"), 24, bottom_lane + 30, width - 48)
    return svg.doc(width, y + 34, str(spec.get("title") or "Schema a blocchi"), "Schema a blocchi"), []


# ====================================================================== vista quotata
FILLS = {"none": "none", "light": "#eef2f7", "accent": "#ffe3cc", "pcb": "#cfe8cf", "dark": "#5b5b5b",
         "glass": "#e3f1fb", "metal": "#d9dbde", "wood": "#ead2ac", "rubber": "#3d3d3d", "green": "#cfe8cf"}
DASH = {"solid": None, "dashed": "6 4", "hidden": "6 4", "center": "14 4 3 4"}


def _shape_box(s: dict) -> tuple[float, float, float, float] | None:
    t = s["type"]
    if t == "rect":
        return s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"]
    if t == "circle":
        r = s["d"] / 2
        return s["cx"] - r, s["cy"] - r, s["cx"] + r, s["cy"] + r
    if t in ("line", "dim"):
        return min(s["x1"], s["x2"]), min(s["y1"], s["y2"]), max(s["x1"], s["x2"]), max(s["y1"], s["y2"])
    if t in ("polyline", "polygon"):
        xs, ys = [p[0] for p in s["points"]], [p[1] for p in s["points"]]
        return min(xs), min(ys), max(xs), max(ys)
    if t == "text":
        return s["x"], s["y"], s["x"], s["y"]
    return None


def _parse_shapes(view: dict, vi: int, problems: list[str]) -> list[dict]:
    out = []
    for i, s in enumerate((view.get("shapes") or [])[:MAX_SHAPES]):
        if not isinstance(s, dict):
            continue
        t = str(s.get("type") or "").lower()
        where = f"vista {vi + 1}, forma {i + 1} ({t or '?'})"
        n = lambda k, d=None: _num(s.get(k, d), f"{where}.{k}", problems)   # noqa: E731
        base = {"type": t, "label": str(s.get("label") or "")[:40], "fill": str(s.get("fill") or "none"),
                "style": str(s.get("style") or "solid")}
        if t == "rect":
            base |= {"x": n("x"), "y": n("y"), "w": n("w"), "h": n("h"), "r": n("r", 0)}
            if base["w"] <= 0 or base["h"] <= 0:
                problems.append(f"{where}: w e h devono essere positivi")
                continue
        elif t == "circle":
            d = s.get("d") if s.get("d") is not None else (float(s.get("r") or 0) * 2)
            base |= {"cx": n("cx"), "cy": n("cy"), "d": _num(d, f"{where}.d", problems)}
            if base["d"] <= 0:
                problems.append(f"{where}: serve il diametro d")
                continue
        elif t in ("line", "dim"):
            base |= {"x1": n("x1"), "y1": n("y1"), "x2": n("x2"), "y2": n("y2"),
                     "offset": n("offset", 6 if t == "dim" else 0), "text": str(s.get("text") or "")[:20]}
            if t == "dim" and math.hypot(base["x2"] - base["x1"], base["y2"] - base["y1"]) == 0:
                problems.append(f"{where}: quota lunga zero")
                continue
        elif t in ("polyline", "polygon"):
            pts = []
            for p in s.get("points") or []:
                if isinstance(p, (list, tuple)) and len(p) == 2:
                    pts.append((_num(p[0], where, problems), _num(p[1], where, problems)))
            if len(pts) < 2:
                problems.append(f"{where}: servono almeno 2 punti [[x,y], …]")
                continue
            base["points"] = pts
        elif t == "text":
            base |= {"x": n("x"), "y": n("y"), "text": str(s.get("text") or "")[:60], "size": n("size", 3.5)}
        else:
            problems.append(f"{where}: tipo sconosciuto (usa rect, circle, line, polyline, polygon, text, dim)")
            continue
        out.append(base)
    return out


def render_sketch(spec: dict) -> tuple[str, list[str]]:
    problems: list[str] = []
    views_in = spec.get("views")
    if not views_in and spec.get("shapes"):
        views_in = [{"name": spec.get("view") or "Vista", "shapes": spec["shapes"]}]
    if not isinstance(views_in, list) or not views_in:
        return "", ["servono le viste: views = [{name, shapes: [...]}]"]
    views = []
    for vi, v in enumerate(views_in[:MAX_VIEWS]):
        if not isinstance(v, dict):
            continue
        shapes = _parse_shapes(v, vi, problems)
        if not shapes:
            problems.append(f"vista {vi + 1}: nessuna forma valida")
            continue
        views.append({"name": str(v.get("name") or f"Vista {vi + 1}")[:50], "shapes": shapes})
    if problems:
        return "", problems
    units = str(spec.get("units") or "mm")[:6]

    PANEL_W, MAX_H, ROW_W = 460.0, 380.0, 1500.0
    svg = Svg()
    x0, y0, row_h, right_edge = 24.0, 80.0, 0.0, 640.0
    for v in views:
        boxes = [b for b in (_shape_box(s) for s in v["shapes"] if s["type"] != "dim") if b] or \
            [b for b in (_shape_box(s) for s in v["shapes"]) if b]
        bx0, by0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        bx1, by1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
        cxv, cyv = (bx0 + bx1) / 2, (by0 + by1) / 2
        # le quote vanno sempre FUORI dal pezzo, alla distanza "offset" (il segno non conta)
        for s in v["shapes"]:
            if s["type"] == "dim":
                L = math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"])
                nx, ny = (s["y2"] - s["y1"]) / L, -(s["x2"] - s["x1"]) / L
                mx, my = (s["x1"] + s["x2"]) / 2, (s["y1"] + s["y2"]) / 2
                if (mx - cxv) * nx + (my - cyv) * ny < 0:
                    nx, ny = -nx, -ny
                s["n"] = (nx, ny)
                s["offset"] = max(abs(s["offset"]) or 6, 2)
        span = max(bx1 - bx0, by1 - by0, 1)
        pad = max([abs(s["offset"]) + span * 0.06 for s in v["shapes"] if s["type"] == "dim"] + [span * 0.04])
        minx, miny, maxx, maxy = bx0 - pad, by0 - pad, bx1 + pad, by1 + pad
        w, h = max(maxx - minx, 1e-6), max(maxy - miny, 1e-6)
        sc = min(PANEL_W / w, MAX_H / h, 40.0)
        pw, ph = w * sc, h * sc
        labeled = [s for s in v["shapes"] if s["label"]]
        label_w = max((text_w(s["label"], 11) for s in labeled), default=0) + 40
        panel_w = pw + (label_w if labeled else 0) + 20
        if x0 + panel_w > ROW_W and x0 > 24:
            x0, y0, row_h = 24.0, y0 + row_h + 40, 0.0
        ox, oy = x0 + 10, y0 + 30

        def P(x, y):
            return ox + (x - minx) * sc, oy + (y - miny) * sc

        svg.text(x0 + 10, y0 + 14, v["name"], size=14, weight="bold")
        # griglia leggera ogni 10 unità (5 se il pezzo è piccolo)
        step = 10 if span > 40 else 5
        if span / step <= 80:
            gx0, gy0, gx1, gy1 = minx, miny, maxx, maxy
            gx = math.ceil(gx0 / step) * step
            while gx <= gx1:
                svg.line(*P(gx, gy0), *P(gx, gy1), stroke="#eef0f3", sw=1)
                gx += step
            gy = math.ceil(gy0 / step) * step
            while gy <= gy1:
                svg.line(*P(gx0, gy), *P(gx1, gy), stroke="#eef0f3", sw=1)
                gy += step

        for s in v["shapes"]:
            t, fill, dash = s["type"], FILLS.get(s["fill"], "none"), DASH.get(s["style"])
            thin = 1.0 if s["style"] in ("center", "hidden") else 1.8
            if t == "rect":
                x, y = P(s["x"], s["y"])
                svg.rect(x, y, s["w"] * sc, s["h"] * sc, fill=fill, sw=thin, r=s["r"] * sc, dash=dash)
            elif t == "circle":
                svg.circle(*P(s["cx"], s["cy"]), s["d"] / 2 * sc, fill=fill, sw=thin, dash=dash)
            elif t == "line":
                svg.line(*P(s["x1"], s["y1"]), *P(s["x2"], s["y2"]), sw=thin, dash=dash)
            elif t in ("polyline", "polygon"):
                svg.poly([P(*p) for p in s["points"]], fill=fill if t == "polygon" else "none", sw=thin,
                         closed=t == "polygon", dash=dash)
            elif t == "text":
                svg.text(*P(s["x"], s["y"]), s["text"], size=max(9.0, min(16.0, s["size"] * sc)), fill=INK)

        for s in v["shapes"]:       # quote sopra a tutto
            if s["type"] != "dim":
                continue
            (ax, ay), (bx, by) = P(s["x1"], s["y1"]), P(s["x2"], s["y2"])
            L = math.hypot(bx - ax, by - ay)
            ux, uy = (bx - ax) / L, (by - ay) / L
            nx, ny = s["n"]                       # verso l'esterno del pezzo
            off = s["offset"] * sc
            a2, b2 = (ax + nx * off, ay + ny * off), (bx + nx * off, by + ny * off)
            svg.line(ax + nx * 3, ay + ny * 3, a2[0] + nx * 4, a2[1] + ny * 4, stroke=MUTED, sw=0.8)
            svg.line(bx + nx * 3, by + ny * 3, b2[0] + nx * 4, b2[1] + ny * 4, stroke=MUTED, sw=0.8)
            svg.line(*a2, *b2, stroke=ORANGE, sw=1.2)
            ang = math.atan2(uy, ux)
            svg.arrow(*b2, ang, ORANGE, 7)
            svg.arrow(*a2, ang + math.pi, ORANGE, 7)
            length = math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"])
            label = s["text"] or _fmt(length)
            deg = math.degrees(ang)
            if deg > 89.5 or deg <= -90.5:            # testo sempre leggibile: da sinistra a destra o dal basso in alto
                deg += 180
            deg = (deg + 180) % 360 - 180
            r = math.radians(deg)
            up = (math.sin(r), -math.cos(r))      # dove "salgono" le lettere
            out = 4 if up[0] * nx + up[1] * ny > 0 else 15
            mx, my = (a2[0] + b2[0]) / 2 + nx * out, (a2[1] + b2[1]) / 2 + ny * out
            svg.text(mx, my, label, size=11, fill=ORANGE, anchor="middle", weight="bold",
                     rotate=deg if abs(deg) > 0.5 else None)

        # etichette a lato, in colonna, con la linea di richiamo
        if labeled:
            lx = ox + pw + 30
            anchors = []
            centers = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in (_shape_box(s) for s in labeled)]
            for s in labeled:
                b = _shape_box(s)
                ax_, ay_ = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                inside = [c for c in centers if c != (ax_, ay_) and b[0] < c[0] < b[2] and b[1] < c[1] < b[3]]
                if inside:            # contenitore (custodia, mobile): richiamo vicino al bordo, non sul contenuto
                    ax_, ay_ = b[2] - min(2.0, (b[2] - b[0]) * 0.08), b[1] + min(2.0, (b[3] - b[1]) * 0.15)
                cx, cy = P(ax_, ay_) if s["type"] != "text" else P(s["x"], s["y"])
                anchors.append((cy, cx, s["label"]))
            anchors.sort()
            ly = oy
            for cy, cx, lab in anchors:
                ty = max(ly, cy)
                svg.line(cx, cy, lx - 4, ty - 4, stroke=MUTED, sw=0.8)
                svg.circle(cx, cy, 2, fill=MUTED, stroke=MUTED, sw=0.5)
                svg.text(lx, ty, lab, size=11)
                ly = ty + 16
            ph = max(ph, ly - oy)
        svg.text(x0 + 10, oy + ph + 18, f"misure in {units}", size=10, fill=MUTED)
        right_edge = max(right_edge, x0 + panel_w)
        x0 += panel_w + 24
        row_h = max(row_h, ph + 60)
    total_h = y0 + row_h
    width = right_edge + 24
    y = _notes(svg, spec.get("notes"), 24, total_h, width - 48)
    return svg.doc(width, y + 34, str(spec.get("title") or "Disegno"), "Disegno quotato"), []


# ====================================================================== design del prodotto
FINISHES = ("matte", "gloss", "metal", "glass", "screen", "flat", "fabric")
ROLE_DEFAULTS = {"body": "#3a3d42", "strap": "#5b6068", "accent": ORANGE, "screen": "#121417", "metal": "#b9bdc3",
                 "glass": "#bfe3f5", "light": "#eceff2", "dark": "#1f2124", "led": "#33d17a", "button": "#2b2d31"}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
PATH_OK = re.compile(r"^[MLCQZmlcqz0-9eE.,\s+-]+$")


def _rgb(c: str) -> tuple[int, int, int]:
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def _mix(c: str, other: tuple[int, int, int], t: float) -> str:
    r, g, b = _rgb(c)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip((r, g, b), other))


def lighten(c: str, t: float) -> str:
    return _mix(c, (255, 255, 255), t)


def darken(c: str, t: float) -> str:
    return _mix(c, (0, 0, 0), t)


def _path_points(d: str) -> list[tuple[float, float]]:
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?(?:[eE]-?\d+)?", d)]
    return list(zip(nums[0::2], nums[1::2]))


def _parse_product_shapes(view: dict, vi: int, problems: list[str]) -> list[dict]:
    out = []
    for i, s in enumerate((view.get("shapes") or [])[:MAX_SHAPES]):
        if not isinstance(s, dict):
            continue
        t = str(s.get("type") or "").lower()
        where = f"vista {vi + 1}, forma {i + 1} ({t or '?'})"
        n = lambda k, d=None: _num(s.get(k, d), f"{where}.{k}", problems)   # noqa: E731
        finish = str(s.get("finish") or "matte").lower()
        base = {"type": t, "color": str(s.get("color") or "body"), "finish": finish if finish in FINISHES else "matte",
                "opacity": max(0.05, min(1.0, n("opacity", 1))), "outline": s.get("outline", True) is not False}
        if t == "rect":
            base |= {"x": n("x"), "y": n("y"), "w": n("w"), "h": n("h"), "r": n("r", 0)}
            if base["w"] <= 0 or base["h"] <= 0:
                problems.append(f"{where}: w e h devono essere positivi")
                continue
            base["box"] = (base["x"], base["y"], base["x"] + base["w"], base["y"] + base["h"])
        elif t in ("circle", "ellipse"):
            if t == "circle":
                d = s.get("d") if s.get("d") is not None else (float(s.get("r") or 0) * 2)
                rx = ry = _num(d, f"{where}.d", problems) / 2
            else:
                rx, ry = n("rx"), n("ry")
            base |= {"cx": n("cx"), "cy": n("cy"), "rx": rx, "ry": ry}
            if rx <= 0 or ry <= 0:
                problems.append(f"{where}: dimensione mancante (d per circle, rx e ry per ellipse)")
                continue
            base["box"] = (base["cx"] - rx, base["cy"] - ry, base["cx"] + rx, base["cy"] + ry)
        elif t in ("polygon", "polyline"):
            pts = [(_num(p[0], where, problems), _num(p[1], where, problems)) for p in s.get("points") or []
                   if isinstance(p, (list, tuple)) and len(p) == 2]
            if len(pts) < 2:
                problems.append(f"{where}: servono almeno 2 punti [[x,y], …]")
                continue
            base["points"] = pts
            base["width"] = n("width", 1)
            base["box"] = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts),
                           max(p[1] for p in pts))
        elif t == "path":
            d = str(s.get("d") or "").strip()
            if not d or not PATH_OK.match(d) or not d.lstrip().upper().startswith("M"):
                problems.append(f"{where}: d deve usare solo M, L, C, Q, Z con coordinate assolute (es. 'M0,0 L10,0 "
                                f"Q15,5 10,10 Z')")
                continue
            if re.search(r"[mlcq]", d):
                problems.append(f"{where}: usa i comandi in MAIUSCOLO (coordinate assolute)")
                continue
            pts = _path_points(d)
            if len(pts) < 2:
                problems.append(f"{where}: percorso troppo corto")
                continue
            base |= {"d": d[:4000], "closed": "Z" in d.upper(), "width": n("width", 1)}
            base["box"] = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts),
                           max(p[1] for p in pts))
        elif t == "text":
            base |= {"x": n("x"), "y": n("y"), "text": str(s.get("text") or "")[:40], "size": n("size", 3),
                     "anchor": s.get("anchor") if s.get("anchor") in ("start", "middle", "end") else "middle",
                     "weight": "bold" if s.get("bold") else "normal"}
            base["box"] = (base["x"], base["y"], base["x"], base["y"])
        else:
            problems.append(f"{where}: tipo sconosciuto (usa rect, circle, ellipse, polygon, polyline, path, text)")
            continue
        out.append(base)
    return out


class _Paint:
    """Gradienti per materiali e finiture, uno per (colore, finitura): l'effetto 3D senza filtri SVG."""

    def __init__(self, svg: Svg, prefix: str):
        self.svg, self.prefix, self.made = svg, prefix, {}

    def fill(self, color: str, finish: str) -> str:
        key = (color, finish)
        if finish == "flat":
            return color
        if key in self.made:
            return f"url(#{self.made[key]})"
        gid = f"{self.prefix}{len(self.made)}"
        self.made[key] = gid
        if finish == "metal":
            stops = [(0, lighten(color, .45)), (.35, color), (.55, darken(color, .22)), (.75, lighten(color, .3)),
                     (1, darken(color, .25))]
            xy = 'x1="0" y1="0" x2="1" y2="1"'
        elif finish == "gloss":
            stops = [(0, lighten(color, .35)), (.45, lighten(color, .05)), (1, darken(color, .22))]
            xy = 'x1="0" y1="0" x2="0" y2="1"'
        elif finish == "glass":
            stops = [(0, lighten(color, .6)), (.5, color), (1, lighten(color, .25))]
            xy = 'x1="0" y1="0" x2="1" y2="1"'
        elif finish == "screen":
            stops = [(0, lighten(color, .14)), (.48, color), (.52, darken(color, .1)), (1, darken(color, .25))]
            xy = 'x1="0" y1="0" x2="1" y2="1"'
        elif finish == "fabric":
            stops = [(0, lighten(color, .08)), (.5, color), (1, darken(color, .12))]
            xy = 'x1="0" y1="0" x2="0" y2="1"'
        else:   # matte
            stops = [(0, lighten(color, .14)), (1, darken(color, .14))]
            xy = 'x1="0" y1="0" x2="0" y2="1"'
        st = "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in stops)
        self.svg.add(f'<defs><linearGradient id="{gid}" {xy}>{st}</linearGradient></defs>')
        return f"url(#{gid})"


def _product_view(svg: Svg, shapes: list[dict], colors: dict, box: tuple, ox: float, oy: float, sc: float,
                  prefix: str, shadow: bool = True) -> None:
    """Disegna una vista: tutto in mm dentro un gruppo scalato, i tratti restano sottili."""
    bx0, by0, bx1, by1 = box
    paint = _Paint(svg, prefix)
    if shadow:   # ombra morbida sotto il prodotto (gradiente radiale: niente filtri)
        sid = prefix + "sh"
        svg.add(f'<defs><radialGradient id="{sid}"><stop offset="0" stop-color="#000" stop-opacity="0.28"/>'
                f'<stop offset="1" stop-color="#000" stop-opacity="0"/></radialGradient></defs>')
        w, h = bx1 - bx0, by1 - by0
        svg.add(f'<ellipse cx="{ox + (w / 2) * sc:.1f}" cy="{oy + (h + max(h * 0.05, 1.5)) * sc:.1f}" '
                f'rx="{w * 0.48 * sc:.1f}" ry="{max(h * 0.06, 1.2) * sc:.1f}" fill="url(#{sid})"/>')
    svg.add(f'<g transform="translate({ox - bx0 * sc:.2f} {oy - by0 * sc:.2f}) scale({sc:.4f})">')
    sw = 1.1 / sc
    for s in shapes:
        raw = s["color"]
        color = raw if HEX.match(raw) else colors.get(raw) or ROLE_DEFAULTS.get(raw) or ROLE_DEFAULTS["body"]
        if not HEX.match(color):
            color = ROLE_DEFAULTS["body"]
        fill = paint.fill(color, s["finish"])
        stroke = f'stroke="{darken(color, .4)}" stroke-width="{sw:.3f}"' if s["outline"] else 'stroke="none"'
        op = f' fill-opacity="{0.45 if s["finish"] == "glass" else 1:.2f}" opacity="{s["opacity"]:.2f}"'
        t = s["type"]
        if t == "rect":
            svg.add(f'<rect x="{s["x"]}" y="{s["y"]}" width="{s["w"]}" height="{s["h"]}" rx="{s["r"]}" '
                    f'fill="{fill}" {stroke}{op}/>')
            if s["finish"] in ("gloss", "screen", "glass"):   # riflesso: una striscia chiara in alto
                hh = s["h"] * 0.32
                svg.add(f'<rect x="{s["x"] + s["w"] * 0.06:.2f}" y="{s["y"] + s["h"] * 0.06:.2f}" '
                        f'width="{s["w"] * 0.88:.2f}" height="{hh:.2f}" rx="{max(s["r"] * 0.7, 0):.2f}" '
                        f'fill="#ffffff" opacity="{0.10 if s["finish"] == "screen" else 0.22}"/>')
        elif t in ("circle", "ellipse"):
            svg.add(f'<ellipse cx="{s["cx"]}" cy="{s["cy"]}" rx="{s["rx"]}" ry="{s["ry"]}" fill="{fill}" '
                    f'{stroke}{op}/>')
            if s["finish"] in ("gloss", "glass", "metal"):
                svg.add(f'<ellipse cx="{s["cx"] - s["rx"] * 0.3:.2f}" cy="{s["cy"] - s["ry"] * 0.35:.2f}" '
                        f'rx="{s["rx"] * 0.35:.2f}" ry="{s["ry"] * 0.22:.2f}" fill="#ffffff" opacity="0.35"/>')
        elif t in ("polygon", "polyline"):
            pts = " ".join(f"{x},{y}" for x, y in s["points"])
            if t == "polygon":
                svg.add(f'<polygon points="{pts}" fill="{fill}" {stroke} stroke-linejoin="round"{op}/>')
            else:
                svg.add(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="{s["width"]}" '
                        f'stroke-linecap="round" stroke-linejoin="round" opacity="{s["opacity"]:.2f}"/>')
        elif t == "path":
            if s["closed"]:
                svg.add(f'<path d="{_t(s["d"])}" fill="{fill}" {stroke} stroke-linejoin="round"{op}/>')
            else:
                svg.add(f'<path d="{_t(s["d"])}" fill="none" stroke="{color}" stroke-width="{s["width"]}" '
                        f'stroke-linecap="round" opacity="{s["opacity"]:.2f}"/>')
        elif t == "text":
            svg.add(f'<text x="{s["x"]}" y="{s["y"]}" font-size="{s["size"]}" fill="{color}" '
                    f'text-anchor="{s["anchor"]}" font-weight="{s["weight"]}" {FONT}>{_t(s["text"])}</text>')
    svg.add("</g>")


def render_product(spec: dict) -> tuple[str, list[str]]:
    if str(spec.get("template") or "").lower() in ("bracciale", "band", "fascia"):
        from .wearable import expand_band
        spec, problems = expand_band(spec)
        if problems:
            return "", problems
    problems: list[str] = []
    views_in = spec.get("views")
    if not isinstance(views_in, list) or not views_in:
        return "", ["servono le viste: views = [{name, shapes: [...]}] (es. Fronte, Profilo, Retro)"]
    views = []
    for vi, v in enumerate(views_in[:4]):
        if not isinstance(v, dict):
            continue
        shapes = _parse_product_shapes(v, vi, problems)
        if not shapes:
            problems.append(f"vista {vi + 1}: nessuna forma valida")
            continue
        boxes = [s["box"] for s in shapes]
        box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        if box[2] - box[0] <= 0 or box[3] - box[1] <= 0:
            problems.append(f"vista {vi + 1}: le forme non hanno dimensioni")
            continue
        views.append({"name": str(v.get("name") or f"Vista {vi + 1}")[:40], "shapes": shapes, "box": box})
    colorways = []
    for i, cw in enumerate((spec.get("colorways") or [])[:5]):
        if not isinstance(cw, dict):
            continue
        cols = {k: v for k, v in (cw.get("colors") or {}).items() if isinstance(v, str) and HEX.match(v)}
        bad = [k for k, v in (cw.get("colors") or {}).items() if not (isinstance(v, str) and HEX.match(v))]
        if bad:
            problems.append(f"colore '{bad[0]}' della variante {i + 1}: usa il formato #RRGGBB")
        colorways.append({"name": str(cw.get("name") or f"Variante {i + 1}")[:24], "colors": cols})
    if problems:
        return "", problems
    if not colorways:
        colorways = [{"name": "", "colors": {}}]

    svg = Svg()
    title = str(spec.get("title") or "Design del prodotto")
    tagline = str(spec.get("tagline") or "")[:120]
    GAP = 70.0
    top = 120.0 if tagline else 96.0
    if tagline:
        svg.text(24, 82, tagline, size=15, fill=INK)
    # stessa scala per tutte le viste: le proporzioni tra fronte, profilo e retro restano vere
    ws = [v["box"][2] - v["box"][0] for v in views]
    hs = [v["box"][3] - v["box"][1] for v in views]
    sc = min((1180 - GAP * (len(views) - 1)) / sum(ws), 380 / max(hs), 14.0)
    max_h = max(hs) * sc
    x = 40.0
    for vi, v in enumerate(views):
        pw, ph = ws[vi] * sc, hs[vi] * sc
        oy = top + 20 + (max_h - ph) / 2
        _product_view(svg, v["shapes"], colorways[0]["colors"], v["box"], x, oy, sc, f"p{vi}g")
        svg.text(x + pw / 2, top + 20 + max_h + 40, v["name"], size=12, fill=MUTED, anchor="middle")
        x += pw + GAP
    width = max(x - GAP + 40, 860.0)
    y = top + 20 + max_h + 90

    # varianti di colore: la prima vista, piccola, in ogni variante
    if len(colorways) > 1 or colorways[0]["name"]:
        svg.text(24, y, "Colori", size=15, weight="bold")
        v = views[0]
        bx0, by0, bx1, by1 = v["box"]
        sc = min(120 / (bx1 - bx0), 110 / (by1 - by0))
        cx = 40.0
        for ci, cw in enumerate(colorways):
            _product_view(svg, v["shapes"], cw["colors"], v["box"], cx, y + 20, sc, f"c{ci}g", shadow=False)
            svg.text(cx + (bx1 - bx0) * sc / 2, y + 20 + (by1 - by0) * sc + 22, cw["name"], size=12, anchor="middle",
                     weight="bold")
            sx = cx + (bx1 - bx0) * sc / 2 - 9 * min(len(cw["colors"]), 6)
            for k, (_, col) in enumerate(list(cw["colors"].items())[:6]):
                svg.circle(sx + k * 18 + 9, y + 20 + (by1 - by0) * sc + 38, 6, fill=col, stroke=darken(col, .3), sw=1)
            cx += max((bx1 - bx0) * sc, 120) + 50
        width = max(width, cx)
        y += 20 + (by1 - by0) * sc + 70

    # materiali e caratteristiche, su due colonne
    mats = [m for m in (spec.get("materials") or []) if isinstance(m, dict)][:10]
    feats = [str(f)[:90] for f in (spec.get("features") or [])][:10]
    col2 = width / 2 + 10
    y0 = y
    if mats:
        svg.text(24, y, "Materiali e finiture", size=15, weight="bold")
        yy = y + 24
        for m in mats:
            col = str(m.get("color") or "")
            col = col if HEX.match(col) else colorways[0]["colors"].get(col) or ROLE_DEFAULTS.get(col)
            if col:
                svg.circle(32, yy - 4, 6, fill=col, stroke=darken(col, .3), sw=1)
            svg.add(f'<text x="46" y="{yy:.1f}" font-size="12" fill="{INK}" {FONT}><tspan font-weight="bold">'
                    f'{_t(str(m.get("part") or "")[:30])}:</tspan> {_t(str(m.get("material") or "")[:60])}</text>')
            yy += 20
        y = max(y, yy)
    if feats:
        fx = col2 if mats else 24
        svg.text(fx, y0, "Caratteristiche", size=15, weight="bold")
        yy = y0 + 24
        for f in feats:
            for i, ln in enumerate(_wrap(f, int((width - fx - 30) / 7))):
                svg.text(fx + 8, yy, ("• " if i == 0 else "  ") + ln, size=12)
                yy += 17
        y = max(y, yy)
    if spec.get("size"):
        svg.text(24, y + 14, f"Ingombro: {str(spec['size'])[:60]}", size=12, fill=MUTED)
        y += 20
    y = _notes(svg, spec.get("notes"), 24, y + 6, width - 48)
    return svg.doc(width, y + 34, title, "Design del prodotto"), []


RENDERERS = {"collegamenti": render_wiring, "blocchi": render_blocks, "vista": render_sketch,
             "prodotto": render_product}


def render(kind: str, spec: dict) -> tuple[str, list[str]]:
    if kind not in RENDERERS:
        return "", [f"tipo '{kind}' sconosciuto: usa {', '.join(KINDS)}"]
    if not isinstance(spec, dict):
        return "", ["spec deve essere un oggetto JSON"]
    try:
        return RENDERERS[kind](spec)
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as e:   # spec strana: si corregge, non si rompe
        return "", [f"disegno non valido ({type(e).__name__}: {e})"]
