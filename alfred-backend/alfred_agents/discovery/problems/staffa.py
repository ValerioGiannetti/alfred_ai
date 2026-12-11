"""Staffa a sbalzo più leggera: piastra fissata a sinistra, carico a destra, verificata con gli elementi finiti.

Il candidato restituisce la forma come griglia di 0/1 (materiale sì/no) sulla zona di progetto. Il verificatore:
- forma e dimensioni della griglia, materiale sotto il carico e attaccato al supporto;
- spessore minimo stampabile (ogni elemento pieno dentro almeno un quadrato 2×2 pieno);
- FEM piano: tensione di von Mises massima ≤ ammissibile (snervamento / coefficiente di sicurezza) e freccia sotto
  il carico ≤ limite. La tensione ignora la prima colonna (singolarità dell'incastro ideale) come si fa nei calcoli.
Punteggio: 100·(1 − frazione di materiale) se rispetta tutto; altrimenti negativo, proporzionale alle violazioni.
Riferimento: ottimizzazione topologica classica (SIMP, minima cedevolezza) con la frazione minima che rispetta gli
stessi vincoli dopo la soglia a 0/1.
"""
from __future__ import annotations

import io
import math

import numpy as np

from ..fem2d import Grid
from . import Eval, Problem

MATERIALS = {   # E (MPa), snervamento (MPa), densità (g/cm³)
    "pla": (3500, 50, 1.24), "petg": (2100, 45, 1.27), "abs": (2200, 40, 1.04), "nylon": (1800, 45, 1.14),
    "alluminio": (69000, 240, 2.70), "acciaio": (210000, 235, 7.85),
}


def setup(p: dict):
    L, H = float(p["L"]), float(p["H"])
    h = max(0.5, math.sqrt(L * H / 3200))
    h = round(h * 2) / 2
    nx, ny = max(8, int(round(L / h))), max(4, int(round(H / h)))
    E, sy, rho = MATERIALS.get(str(p["materiale"]).lower(), MATERIALS["pla"])
    return nx, ny, h, E, sy, rho


def _load_nodes(nx: int, ny: int, h: float) -> list[int]:
    """Nodi del bordo destro su cui si distribuisce il carico (una zona di 4 mm a metà altezza)."""
    half = max(1, int(round(2 / h)))
    mid = ny // 2
    return list(range(max(0, mid - half), min(ny, mid + half) + 1))


def describe(p: dict) -> str:
    nx, ny, h, E, sy, rho = setup(p)
    allow = sy / p["sicurezza"]
    js = _load_nodes(nx, ny, h)
    return (
        f"Progetta la STAFFA A SBALZO più leggera possibile. Zona di progetto: piastra {p['L']:g} × {p['H']:g} mm, "
        f"spessore {p['t']:g} mm, materiale {p['materiale']} (E = {E} MPa, snervamento {sy} MPa).\n"
        f"Il bordo SINISTRO (x = 0) è incastrato; un carico di {p['P']:g} N verso il BASSO è applicato sul bordo "
        f"DESTRO, distribuito tra y = {js[0] * h:g} e {js[-1] * h:g} mm.\n"
        f"`solve()` restituisce la forma come lista di {ny} righe × {nx} colonne di 0/1 (1 = materiale): riga 0 = "
        f"in BASSO (y da 0 a {h:g} mm), colonna 0 = a sinistra; ogni cella è un quadrato di {h:g} mm.\n"
        f"Vincoli (verificati con gli elementi finiti):\n"
        f"- tensione di von Mises ≤ {allow:.1f} MPa (snervamento / {p['sicurezza']:g}), esclusa la prima colonna;\n"
        f"- freccia verticale sotto il carico ≤ {p['freccia_max']:g} mm;\n"
        f"- materiale nelle celle dell'ultima colonna sotto il carico (righe {js[0]}…{js[-1] - 1}) e almeno una cella "
        f"piena nella prima colonna;\n"
        f"- stampabile: ogni cella piena deve far parte di almeno un quadrato 2×2 tutto pieno (niente aste da 1 "
        f"cella).\n"
        f"Punteggio = 100 × (1 − frazione di materiale) se rispetta tutto; altrimenti negativo. Più alto = meglio.\n"
        f"Idee: travature reticolari (triangoli), archi, profili a I con fori, forme a corda e puntone che vanno dal "
        f"carico all'incastro; lo sforzo è massimo vicino all'incastro, in alto e in basso. Puoi generare la forma "
        f"con funzioni geometriche (segmenti spessi, cerchi da togliere) e anche fare una piccola ricerca interna, "
        f"ma il tempo è limitato a {int(PROBLEM.timeout)} s di CPU.")


def initial(p: dict) -> str:
    nx, ny, h, *_ = setup(p)
    return f'''import numpy as np

NX, NY = {nx}, {ny}     # colonne (x), righe (y, riga 0 in basso); celle da {h:g} mm


def thick_segment(grid, x0, y0, x1, y1, w):
    """Riempie un segmento spesso w celle tra (x0, y0) e (x1, y1), in celle."""
    ys, xs = np.mgrid[0:NY, 0:NX]
    px, py = xs + 0.5, ys + 0.5
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    s = np.clip(((px - x0) * dx + (py - y0) * dy) / L2, 0, 1)
    d = np.hypot(px - (x0 + s * dx), py - (y0 + s * dy))
    grid[d <= w / 2] = 1


def solve():
    g = np.zeros((NY, NX), dtype=int)
    # partenza: due aste (corda in alto e puntone in basso) che dal carico vanno all'incastro, più un montante
    w = max(3, NY // 6)
    thick_segment(g, 0, NY - w / 2, NX, NY / 2, w)
    thick_segment(g, 0, w / 2, NX, NY / 2, w)
    thick_segment(g, NX - w / 2, NY * 0.2, NX - w / 2, NY * 0.8, w)
    return g
'''


def _grid(res, nx, ny):
    a = np.asarray(res, dtype=float)
    if a.shape != (ny, nx):
        raise ValueError(f"la griglia deve essere {ny} righe × {nx} colonne, è {a.shape}")
    return (a > 0.5).astype(np.int8)


def analyze(mask: np.ndarray, p: dict) -> dict:
    nx, ny, h, E, sy, rho = setup(p)
    g = Grid(nx, ny, h, float(p["t"]))
    Ee = np.where(mask.ravel() > 0, E, E * 1e-6)
    fixed = np.array([d for j in range(ny + 1) for d in (2 * g.node(0, j), 2 * g.node(0, j) + 1)])
    js = _load_nodes(nx, ny, h)
    F = np.zeros(g.ndof)
    for j in js:
        F[2 * g.node(nx, j) + 1] = -float(p["P"]) / len(js)
    u = g.solve(Ee, fixed, F)
    vm = g.von_mises(u, Ee).reshape(ny, nx) * mask
    defl = float(-np.mean([u[2 * g.node(nx, j) + 1] for j in js]))
    return {"u": u, "vm": vm, "freccia": defl, "sigma_max": float(vm[:, 1:].max()), "grid": g}


def _thin(mask: np.ndarray) -> np.ndarray:
    full = mask[:-1, :-1] & mask[1:, :-1] & mask[:-1, 1:] & mask[1:, 1:]
    cover = np.zeros_like(mask)
    for dy in (0, 1):
        for dx in (0, 1):
            cover[dy:dy + full.shape[0], dx:dx + full.shape[1]] |= full
    return (mask > 0) & (cover == 0)


def _connected_to_load(mask: np.ndarray, rows: list[int]) -> np.ndarray:
    ny, nx = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    stack = [(r, nx - 1) for r in rows if mask[r, nx - 1]]
    for r, c in stack:
        seen[r, c] = True
    while stack:
        r, c = stack.pop()
        for rr, cc in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
            if 0 <= rr < ny and 0 <= cc < nx and mask[rr, cc] and not seen[rr, cc]:
                seen[rr, cc] = True
                stack.append((rr, cc))
    return seen


def evaluate(res, p: dict) -> Eval:
    nx, ny, h, E, sy, rho = setup(p)
    try:
        mask = _grid(res, nx, ny)
    except (ValueError, TypeError) as e:
        return Eval(-1000, False, feedback=str(e))
    vf = float(mask.mean())
    js = _load_nodes(nx, ny, h)
    rows = list(range(js[0], js[-1]))
    viol, notes = 0.0, []
    missing = sum(1 for r in rows if not mask[r, nx - 1])
    if missing:
        viol += missing / len(rows) * 5
        notes.append(f"mancano {missing} celle sotto il carico (ultima colonna, righe {rows[0]}…{rows[-1]})")
    path = _connected_to_load(mask, rows)
    if not path[:, 0].any():
        return Eval(-500 - 100 * (1 - path.mean()), False, {"frazione": round(vf, 4)},
                    "il materiale sotto il carico NON è collegato all'incastro (colonna 0): la staffa non regge")
    islands = int(mask.sum() - path.sum())
    thin = _thin(mask)
    if thin.any():
        viol += thin.sum() / max(mask.sum(), 1) * 20
        ys, xs = np.nonzero(thin)
        notes.append(f"{int(thin.sum())} celle troppo sottili (non in un quadrato 2×2 pieno), es. riga {ys[0]} "
                     f"colonna {xs[0]}")
    a = analyze(mask, p)
    allow = sy / float(p["sicurezza"])
    s_ratio = a["sigma_max"] / allow
    d_ratio = a["freccia"] / float(p["freccia_max"])
    if s_ratio > 1:
        viol += (s_ratio - 1) * 10
        r, c = np.unravel_index(np.argmax(a["vm"][:, 1:]), a["vm"][:, 1:].shape)
        notes.append(f"tensione {a['sigma_max']:.1f} MPa > {allow:.1f} (massima a riga {r}, colonna {c + 1}): "
                     f"rinforza lì")
    if d_ratio > 1:
        viol += (d_ratio - 1) * 10
        notes.append(f"freccia {a['freccia']:.3f} mm > {p['freccia_max']:g}: serve più rigidezza (altezza delle "
                     f"aste, triangolazione)")
    mass = float(mask.sum()) * h * h * float(p["t"]) / 1000 * rho
    m = {"frazione_materiale": round(vf, 4), "massa_g": round(mass, 2), "sigma_max_MPa": round(a["sigma_max"], 2),
         "sigma_amm_MPa": round(allow, 2), "freccia_mm": round(a["freccia"], 4), "isole": islands,
         "celle_sottili": int(thin.sum())}
    if viol > 0:
        return Eval(-viol - 0.01 * vf, False, m, "non rispetta i vincoli: " + "; ".join(notes))
    extra = f"; {islands} celle staccate dal percorso del carico (peso inutile)" if islands else ""
    return Eval(100 * (1 - vf), True, m,
                f"valida: materiale {vf:.1%}, massa {mass:.1f} g, tensione {a['sigma_max']:.1f}/{allow:.1f} MPa, "
                f"freccia {a['freccia']:.3f}/{p['freccia_max']:g} mm{extra}")


# --------------------------------------------------------------------------- riferimento SIMP
def _simp(p: dict, volfrac: float, iters: int = 40, rmin: float = 1.5) -> np.ndarray:
    nx, ny, h, E, sy, rho = setup(p)
    g = Grid(nx, ny, h, float(p["t"]))
    fixed = np.array([d for j in range(ny + 1) for d in (2 * g.node(0, j), 2 * g.node(0, j) + 1)])
    js = _load_nodes(nx, ny, h)
    F = np.zeros(g.ndof)
    for j in js:
        F[2 * g.node(nx, j) + 1] = -float(p["P"]) / len(js)
    x = np.full(nx * ny, volfrac)
    # filtro di densità
    r = int(math.ceil(rmin))
    yy, xx = np.mgrid[0:ny, 0:nx]
    cy, cx = yy.ravel(), xx.ravel()
    Hrows, Hcols, Hvals = [], [], []
    for k in range(nx * ny):
        dy, dx = cy - cy[k], cx - cx[k]
        near = (np.abs(dy) <= r) & (np.abs(dx) <= r)
        w = np.maximum(0, rmin - np.hypot(dy[near], dx[near]))
        idx = np.nonzero(near)[0]
        Hrows += [k] * len(idx)
        Hcols += list(idx)
        Hvals += list(w)
    from scipy.sparse import csr_matrix
    Hm = csr_matrix((Hvals, (Hrows, Hcols)), shape=(nx * ny, nx * ny))
    Hs = np.asarray(Hm.sum(axis=1)).ravel()
    xp = x.copy()
    for _ in range(iters):
        Ee = E * 1e-6 + xp ** 3 * (E - E * 1e-6)
        u = g.solve(Ee, fixed, F)
        ce = g.compliance_sens(u)
        dc = -3 * xp ** 2 * (E - E * 1e-6) * ce
        dc = Hm @ (dc / Hs)
        l1, l2 = 1e-9, 1e9
        while (l2 - l1) / (l1 + l2) > 1e-4:
            lm = (l1 + l2) / 2
            xn = np.clip(x * np.sqrt(np.maximum(-dc, 1e-30) / lm), np.maximum(0, x - 0.2), np.minimum(1, x + 0.2))
            xpn = (Hm @ xn) / Hs
            if xpn.mean() > volfrac:
                l1 = lm
            else:
                l2 = lm
        x, xp = xn, xpn
    return xp.reshape(ny, nx)


def reference(p: dict) -> dict:
    """Frazione minima della SIMP classica che, portata a 0/1, rispetta gli stessi vincoli."""
    best = None
    for vf in (0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.7, 0.8):
        dens = _simp(p, vf)
        for thr in (0.5, 0.4, 0.3):
            mask = (dens > thr).astype(np.int8)
            e = evaluate(mask.tolist(), p)
            if e.valid:
                best = {"metodo": "SIMP (minima cedevolezza, filtro di densità, soglia)", "volfrac_simp": vf,
                        "soglia": thr, "punteggio": round(e.score, 3), **e.metrics}
                break
        if best:
            break
    return best or {"metodo": "SIMP", "nota": "nessuna soluzione SIMP valida fino all'80%"}


# --------------------------------------------------------------------------- file per il rapporto
def artifacts(res, p: dict) -> dict[str, bytes]:
    from PIL import Image, ImageDraw
    nx, ny, h, E, sy, rho = setup(p)
    mask = _grid(res, nx, ny)
    a = analyze(mask, p)
    allow = sy / float(p["sicurezza"])
    cell = max(4, int(900 / nx))
    W, H = nx * cell + 120, ny * cell + 80
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    x0, y0 = 60, 40
    vm = a["vm"]
    for r in range(ny):
        for c in range(nx):
            if not mask[r, c]:
                continue
            col = _turbo(min(1.0, vm[r, c] / allow))
            yy = y0 + (ny - 1 - r) * cell
            d.rectangle([x0 + c * cell, yy, x0 + (c + 1) * cell - 1, yy + cell - 1], fill=col)
    # incastro e carico
    d.rectangle([x0 - 14, y0, x0 - 2, y0 + ny * cell], fill=(120, 120, 120))
    for k in range(0, ny * cell, 10):
        d.line([x0 - 24, y0 + k + 10, x0 - 14, y0 + k], fill=(120, 120, 120), width=2)
    js = _load_nodes(nx, ny, h)
    ym = y0 + (ny - (js[0] + js[-1]) / 2) * cell
    xr = x0 + nx * cell + 20
    d.line([xr, ym - 60, xr, ym], fill=(200, 40, 30), width=4)
    d.polygon([(xr - 8, ym - 12), (xr + 8, ym - 12), (xr, ym)], fill=(200, 40, 30))
    d.text((xr - 30, ym - 84), f"{p['P']:g} N", fill=(200, 40, 30), font=_font(14))
    d.text((x0, 12), f"von Mises: blu = basso, rosso = {allow:.1f} MPa (ammissibile) · max {a['sigma_max']:.1f} MPa"
                     f" · freccia {a['freccia']:.3f} mm", fill=(43, 43, 43), font=_font(14))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return {"staffa.png": buf.getvalue(), "staffa.stl": extrude_stl(mask, h, float(p["t"]))}


def _turbo(t: float) -> tuple[int, int, int]:
    """Scala di colori blu → ciano → verde → giallo → rosso."""
    stops = [(0.0, (48, 18, 120)), (0.25, (40, 140, 230)), (0.5, (60, 200, 120)), (0.75, (240, 200, 40)),
             (1.0, (210, 40, 20))]
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if t <= b:
            k = (t - a) / (b - a)
            return tuple(int(ca[i] + (cb[i] - ca[i]) * k) for i in range(3))
    return stops[-1][1]


def _font(size: int):
    from PIL import ImageFont
    for name in ("DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def extrude_stl(mask: np.ndarray, h: float, t: float) -> bytes:
    """STL stampabile: ogni cella piena diventa un parallelepipedo; si emettono solo le facce verso il vuoto."""
    import struct
    ny, nx = mask.shape
    tris = []

    def quad(a, b, c, dd):
        tris.append((a, b, c))
        tris.append((a, c, dd))
    for r in range(ny):
        for c in range(nx):
            if not mask[r, c]:
                continue
            x0, x1, y0, y1 = c * h, (c + 1) * h, r * h, (r + 1) * h
            quad((x0, y0, t), (x1, y0, t), (x1, y1, t), (x0, y1, t))          # sopra
            quad((x0, y0, 0), (x0, y1, 0), (x1, y1, 0), (x1, y0, 0))          # sotto
            if c == 0 or not mask[r, c - 1]:
                quad((x0, y0, 0), (x0, y0, t), (x0, y1, t), (x0, y1, 0))
            if c == nx - 1 or not mask[r, c + 1]:
                quad((x1, y0, 0), (x1, y1, 0), (x1, y1, t), (x1, y0, t))
            if r == 0 or not mask[r - 1, c]:
                quad((x0, y0, 0), (x1, y0, 0), (x1, y0, t), (x0, y0, t))
            if r == ny - 1 or not mask[r + 1, c]:
                quad((x0, y1, 0), (x0, y1, t), (x1, y1, t), (x1, y1, 0))
    out = bytearray(b"Alfred - staffa ottimizzata".ljust(80, b" "))
    out += struct.pack("<I", len(tris))
    for a, b, c in tris:
        n = np.cross(np.subtract(b, a), np.subtract(c, a))
        n = n / (np.linalg.norm(n) or 1)
        out += struct.pack("<12fH", *n, *a, *b, *c, 0)
    return bytes(out)


PROBLEM = Problem(
    id="staffa", domain="meccanica", title="Staffa a sbalzo più leggera (FEM)",
    summary="forma di una staffa incastrata a sinistra e caricata a destra: minima massa con tensione, freccia e "
            "spessori stampabili verificati agli elementi finiti; confronto con l'ottimizzazione topologica SIMP",
    params={"L": 80.0, "H": 40.0, "t": 6.0, "P": 200.0, "materiale": "pla", "sicurezza": 2.5, "freccia_max": 1.0},
    bounds={"L": (20.0, 300.0), "H": (10.0, 150.0), "t": (1.0, 30.0), "P": (1.0, 20000.0), "sicurezza": (1.2, 6.0),
            "freccia_max": (0.05, 20.0)},
    describe=describe, initial=initial, evaluate=evaluate, artifacts=artifacts, reference=reference, timeout=25,
)
