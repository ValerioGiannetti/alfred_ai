"""Dagli STL del motore CAD: render PNG (senza GPU), GLB per il visore 3D dell'app, controlli di stampabilità.

Il render è un pittore classico: triangoli in proiezione ortografica, ordinati dal più lontano, con luce diffusa
e un riflesso; gli spigoli vivi (angolo tra facce > 30°) e i contorni si disegnano come linee, ordinati insieme ai
triangoli così quelli nascosti restano nascosti. Basta Pillow e numpy: funziona in qualsiasi container.
"""
from __future__ import annotations

import io
import math
from pathlib import Path

import numpy as np

PALETTE = ["#3d4148", "#e8772e", "#8ea08a", "#4a7a9b", "#c9a46a", "#9b5d73", "#6f7a3a", "#d8cfc0"]
BG = (255, 255, 255)
INK = (43, 43, 43)
MUTED = (122, 113, 106)

# densità in g/cm³ per la massa: materiali da stampa e da officina
DENSITY = {"pla": 1.24, "petg": 1.27, "abs": 1.04, "asa": 1.07, "tpu": 1.21, "nylon": 1.14, "pc": 1.20,
           "resina": 1.15, "alluminio": 2.70, "acciaio": 7.85, "inox": 8.00, "ottone": 8.50, "rame": 8.96,
           "legno": 0.60, "mdf": 0.75, "plexiglass": 1.18, "silicone": 1.10}

VIEWS = {   # direzione da cui si guarda (verso l'oggetto) e "su" della vista
    "Isometrica": ((-1.0, 1.0, -0.8), (0, 0, 1)),
    "Fronte": ((0.0, 1.0, 0.0), (0, 0, 1)),
    "Lato": ((-1.0, 0.0, 0.0), (0, 0, 1)),
    "Sopra": ((0.0, 0.0, -1.0), (0, 1, 0)),
    "Sotto": ((0.0, 0.0, 1.0), (0, 1, 0)),
}


def hex_rgb(h: str | None, fallback: str) -> tuple[int, int, int]:
    h = (h or fallback).lstrip("#")
    if len(h) != 6:
        h = fallback.lstrip("#")
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return hex_rgb(fallback, "#3d4148")


def load_meshes(workdir: Path, parts: list[dict]):
    import trimesh
    out = []
    for i, p in enumerate(parts):
        m = trimesh.load_mesh(workdir / f"{p['file']}.stl", file_type="stl")
        m.merge_vertices()
        out.append((p, m, hex_rgb(p.get("colore"), PALETTE[i % len(PALETTE)])))
    return out


def _fine(meshes):
    """Il pittore ordina per baricentro dei triangoli: quelli grandi (facce piane) si suddividono, altrimenti un
    fondo piatto può finire disegnato sopra a un pezzo che gli sta davanti. Solo per il render: STL e GLB restano
    leggeri."""
    import trimesh
    out = meshes
    lo = np.min([m.bounds[0] for _, m, _ in out], axis=0) if out else np.zeros(3)
    hi = np.max([m.bounds[1] for _, m, _ in out], axis=0) if out else np.ones(3)
    edge = float(np.linalg.norm(hi - lo)) / 28
    res = []
    for p, m, col in out:
        try:
            v, f = trimesh.remesh.subdivide_to_size(m.vertices, m.faces, max_edge=edge, max_iter=8)
            m2 = trimesh.Trimesh(v, f, process=True)
            if len(m2.faces) < 120_000:
                m = m2
        except Exception:  # noqa: BLE001
            pass
        res.append((p, m, col))
    return res


def _camera(view_dir, up):
    d = np.asarray(view_dir, float)
    d /= np.linalg.norm(d)
    u = np.asarray(up, float)
    r = np.cross(d, u)
    if np.linalg.norm(r) < 1e-6:
        r = np.array([1.0, 0, 0])
    r /= np.linalg.norm(r)
    u = np.cross(r, d)
    return r, u, d          # x schermo, y schermo, profondità (verso l'oggetto)


def _items(meshes, r, u, d, light):
    """Triangoli e spigoli in coordinate vista: (profondità, tipo, punti 2D, colore)."""
    items = []
    for _, m, col in meshes:
        v = m.vertices
        P = np.stack([v @ r, v @ u, v @ d], axis=1)
        tri = P[m.faces]
        n = m.face_normals
        facing = n @ d < 0
        lam = np.clip(-(n @ light), 0, 1)
        half = light + d
        half /= np.linalg.norm(half)
        spec = np.clip(-(n @ half), 0, 1) ** 24
        shade = 0.42 + 0.58 * lam
        base = np.asarray(col, float)
        cols = np.clip(base[None, :] * shade[:, None] + 255 * 0.22 * spec[:, None], 0, 255).astype(int)
        depth = tri[:, :, 2].mean(axis=1)
        for k in np.nonzero(facing)[0]:
            items.append((depth[k], 0, tri[k, :, :2], tuple(cols[k])))
        # spigoli vivi e contorni
        try:
            adj = m.face_adjacency
            ang = m.face_adjacency_angles
            edges = m.face_adjacency_edges
        except Exception:  # noqa: BLE001
            continue
        f0, f1 = facing[adj[:, 0]], facing[adj[:, 1]]
        keep = ((ang > math.radians(30)) & (f0 | f1)) | (f0 ^ f1)
        line = tuple(int(c * 0.35) for c in col)
        for (a, b) in edges[keep]:
            pa, pb = P[a], P[b]
            items.append(((pa[2] + pb[2]) / 2 - 1e-3 * (1 + abs(pa[2])), 1, np.array([pa[:2], pb[:2]]), line))
    items.sort(key=lambda t: -t[0])
    return items


def render_view(meshes, view: str, size: tuple[int, int], ss: int = 2):
    from PIL import Image, ImageDraw
    r, u, d = _camera(*VIEWS[view])
    light = -(0.5 * r - 0.6 * u + 0.6 * d)    # luce dall'alto a sinistra, rispetto alla camera
    light /= np.linalg.norm(light)
    items = _items(meshes, r, u, d, -light)
    if not items:
        return Image.new("RGB", size, BG)
    pts = np.concatenate([it[2] for it in items])
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    W, H = size[0] * ss, size[1] * ss
    pad = 0.08
    sc = min(W * (1 - 2 * pad) / max(hi[0] - lo[0], 1e-6), H * (1 - 2 * pad) / max(hi[1] - lo[1], 1e-6))
    cx, cy = (lo + hi) / 2
    img = Image.new("RGB", (W, H), BG)
    dr = ImageDraw.Draw(img)
    lw = max(1, int(round(ss * 1.1)))
    for _, kind, p2, col in items:
        xy = [(W / 2 + (x - cx) * sc, H / 2 - (y - cy) * sc) for x, y in p2]
        if kind == 0:
            dr.polygon(xy, fill=col, outline=col)
        else:
            dr.line(xy, fill=col, width=lw)
    return img.resize(size, Image.LANCZOS), sc / ss


def sheet(meshes, title: str, subtitle: str, info: dict) -> bytes:
    """Tavola PNG: isometrica grande, tre viste piccole, misure e pezzi."""
    from PIL import Image, ImageDraw, ImageFont
    Wd, Hd = 1400, 900
    img = Image.new("RGB", (Wd, Hd), BG)
    dr = ImageDraw.Draw(img)

    def font(sz, bold=False):
        for name in (("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
                     ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else
                      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")):
            try:
                return ImageFont.truetype(name, sz)
            except OSError:
                continue
        return ImageFont.load_default()

    dr.rectangle([0, 0, Wd, 5], fill=(232, 119, 46))
    dr.text((28, 22), title[:70], fill=INK, font=font(26, True))
    dr.text((28, 58), subtitle[:120], fill=MUTED, font=font(15))
    meshes_r = _fine(meshes)
    iso, _ = render_view(meshes_r, "Isometrica", (860, 640))
    img.paste(iso, (20, 100))
    dr.text((28, 745), "Isometrica", fill=MUTED, font=font(14))
    x0 = 900
    for k, v in enumerate(("Fronte", "Lato", "Sopra", "Sotto")):
        im, _ = render_view(meshes_r, v, (460, 150))
        img.paste(im, (x0, 92 + k * 172))
        dr.text((x0 + 8, 92 + k * 172 + 150), v, fill=MUTED, font=font(13))
    y = 790
    tot = info.get("ingombro_totale_mm")
    if tot:
        dr.text((28, y), f"Ingombro: {tot[0]:g} × {tot[1]:g} × {tot[2]:g} mm", fill=INK, font=font(16, True))
    x = 360
    for (p, _, col) in meshes[:6]:
        dr.ellipse([x, y + 3, x + 14, y + 17], fill=col, outline=tuple(int(c * .6) for c in col))
        label = f"{p['nome']} {p.get('massa_g', '')}{' g' if p.get('massa_g') else ''}"
        dr.text((x + 20, y), label[:28], fill=INK, font=font(14))
        x += 22 + int(dr.textlength(label[:28], font=font(14))) + 24
    if info.get("avvisi"):
        dr.text((28, y + 34), "⚠ " + "; ".join(info["avvisi"])[:150], fill=(176, 72, 26), font=font(14))
    dr.text((Wd - 190, Hd - 26), "Alfred · Officina 3D", fill=MUTED, font=font(12))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


_Z_UP_TO_Y_UP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)


def glb(meshes) -> bytes:
    import trimesh
    scene = trimesh.Scene()
    for p, m, col in meshes:
        mm = m.copy()
        mm.apply_transform(_Z_UP_TO_Y_UP)   # CAD con Z in alto, glTF con Y in alto
        mm.visual = trimesh.visual.ColorVisuals(mm, face_colors=np.tile([*col, 255], (len(mm.faces), 1)))
        scene.add_geometry(mm, node_name=p["nome"], geom_name=p["nome"])
    return scene.export(file_type="glb")


def printability(m, bed=(256, 256, 256), max_overhang_deg: float = 45) -> dict:
    """Per la stampa FDM: sbalzi oltre 45° nell'orientamento migliore tra le sei facce in giù, e se entra nel piano."""
    best = None
    dirs = {"così com'è": (0, 0, -1), "capovolto": (0, 0, 1), "su +X": (1, 0, 0), "su -X": (-1, 0, 0),
            "su +Y": (0, 1, 0), "su -Y": (0, -1, 0)}
    n, area = m.face_normals, m.area_faces
    centers = m.triangles_center
    lim = math.cos(math.radians(90 - max_overhang_deg))
    for name, down in dirs.items():
        dvec = np.asarray(down, float)
        h = centers @ (-dvec)
        bottom = h.min()
        downward = n @ dvec > lim                      # facce rivolte verso il piano oltre l'angolo
        over = downward & (h > bottom + 0.3)           # quelle appoggiate al piano non contano
        a = float(area[over].sum())
        if best is None or a < best[1] - 1e-6:
            best = (name, a)
    ext = sorted(m.extents)
    fits = all(e <= b for e, b in zip(ext, sorted(bed)))
    return {"orientamento_consigliato": best[0], "sbalzi_mm2": round(float(best[1]), 1),
            "sbalzi_percento": round(float(100 * best[1] / max(m.area, 1e-6)), 1), "entra_nel_piano": bool(fits),
            "chiuso": bool(m.is_watertight)}


def analyze(meshes, material: str = "pla", bed=(256, 256, 256)) -> dict:
    dens = DENSITY.get((material or "pla").lower(), 1.24)
    out = {"materiale": material, "densita_g_cm3": dens, "avvisi": []}
    lo, hi = None, None
    for p, m, _ in meshes:
        p["massa_g"] = round(p["volume_mm3"] / 1000 * dens, 1)
        p["stampa"] = printability(m, bed)
        if not p["valido"]:
            out["avvisi"].append(f"{p['nome']}: geometria non valida")
        if not p["stampa"]["chiuso"]:
            out["avvisi"].append(f"{p['nome']}: mesh non chiusa")
        if p["stampa"]["sbalzi_percento"] > 15:
            out["avvisi"].append(f"{p['nome']}: sbalzi {p['stampa']['sbalzi_percento']:g}% (supporti)")
        if not p["stampa"]["entra_nel_piano"]:
            out["avvisi"].append(f"{p['nome']}: non entra nel piano {bed[0]}×{bed[1]}×{bed[2]}")
        b = m.bounds
        lo = b[0] if lo is None else np.minimum(lo, b[0])
        hi = b[1] if hi is None else np.maximum(hi, b[1])
    if lo is not None:
        out["ingombro_totale_mm"] = [round(float(x), 1) for x in (hi - lo)]
    out["massa_totale_g"] = round(sum(p["massa_g"] for p, _, _ in meshes), 1)
    return out
