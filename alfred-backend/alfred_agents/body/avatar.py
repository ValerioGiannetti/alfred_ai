"""Avatar 3D del corpo dalle misure: un manichino parametrico (anelli ellittici raccordati), non una ricostruzione
fotografica. Serve a VEDERE le proporzioni di oggi e quelle dell'obiettivo, nello stile ologramma dell'app.

Le circonferenze misurate (vita, collo, fianchi) si usano così come sono; le altre si stimano da altezza, sesso e
massa grassa/magra. L'obiettivo cambia le circonferenze in base al grasso perso e al muscolo guadagnato
(coefficienti medi: è una visualizzazione, non una previsione esatta).
"""
from __future__ import annotations

import io
import math

import numpy as np

N = 36   # punti per anello


def _ring(cx, cy, z, a, b):
    t = np.linspace(0, 2 * np.pi, N, endpoint=False)
    return np.stack([cx + a * np.cos(t), cy + b * np.sin(t), np.full(N, z)], axis=1)


def _loft(rings: list[np.ndarray], cap: bool = True):
    V = np.concatenate(rings)
    F = []
    for k in range(len(rings) - 1):
        o0, o1 = k * N, (k + 1) * N
        for i in range(N):
            j = (i + 1) % N
            F += [[o0 + i, o0 + j, o1 + j], [o0 + i, o1 + j, o1 + i]]
    if cap:
        c0 = len(V)
        V = np.vstack([V, rings[0].mean(axis=0), rings[-1].mean(axis=0)])
        last = (len(rings) - 1) * N
        for i in range(N):
            j = (i + 1) % N
            F += [[c0, (j), (i)], [c0 + 1, last + i, last + j]]
    return V, np.array(F)


def _ab(circ: float, ratio: float) -> tuple[float, float]:
    """Semiassi di un'ellisse di circonferenza circ e rapporto larghezza/profondità ratio (Ramanujan, inverso)."""
    b = 1.0
    a = ratio
    h = ((a - b) / (a + b)) ** 2
    c1 = math.pi * (a + b) * (1 + 3 * h / (10 + math.sqrt(4 - 3 * h)))
    k = circ / c1
    return a * k, b * k


def circumferences(sex: str, height_cm: float, weight_kg: float, bf: float, waist: float | None,
                   neck: float | None, hip: float | None) -> dict:
    """Circonferenze in cm: misurate se ci sono, altrimenti stimate (medie antropometriche scalate)."""
    H = height_cm
    lean = weight_kg * (1 - bf / 100)
    m = 1.0 if sex == "m" else 0.0
    muscle = lean / (H / 100) ** 2 / (19.5 if sex == "m" else 15.5)       # 1 = massa magra media
    fat = bf / (18 if sex == "m" else 27)                                  # 1 = grasso medio
    c = {
        "collo": neck or (0.21 * H * (0.92 + 0.08 * muscle) * (1 if m else 0.85)),
        "vita": waist or (0.45 * H * (0.8 + 0.2 * fat) * (1 if m else 0.93)),
        "fianchi": hip or (0.54 * H * (0.85 + 0.15 * fat) * (0.97 if m else 1.03)),
    }
    c["torace"] = max(c["vita"] * 1.02, 0.53 * H * (0.85 + 0.1 * muscle + 0.05 * fat) * (1 if m else 0.95))
    c["coscia"] = c["fianchi"] * (0.56 if m else 0.6)
    c["polpaccio"] = 0.21 * H * (0.9 + 0.05 * muscle + 0.05 * fat)
    c["braccio"] = 0.18 * H * (0.8 + 0.12 * muscle + 0.08 * fat) * (1 if m else 0.88)
    c["avambraccio"] = c["braccio"] * 0.85
    c["spalle_larghezza"] = (0.235 if m else 0.215) * H * (0.95 + 0.05 * muscle)
    return {k: round(v, 1) for k, v in c.items()}


def target_circumferences(c: dict, fat_lost_kg: float, muscle_gained_kg: float, sex: str) -> dict:
    t = dict(c)
    fat_coef = {"vita": 0.9, "fianchi": 0.5, "coscia": 0.3, "torace": 0.4, "braccio": 0.15, "collo": 0.1,
                "polpaccio": 0.05, "avambraccio": 0.08}
    mus_coef = {"torace": 0.8, "braccio": 0.6, "avambraccio": 0.3, "coscia": 0.6, "polpaccio": 0.25,
                "collo": 0.2, "spalle_larghezza": 0.35}
    k = 1.0 if sex == "m" else 0.8
    for key, v in fat_coef.items():
        t[key] -= v * fat_lost_kg * k
    for key, v in mus_coef.items():
        t[key] += v * muscle_gained_kg
    return {key: round(max(v, c[key] * 0.75), 1) for key, v in t.items()}


def body_mesh(height_cm: float, c: dict, sex: str):
    """Mesh del manichino in metri (z in alto, fronte verso −Y), in A-pose."""
    import trimesh
    H = height_cm / 100
    parts = []

    def cm(v):
        return v / 100
    # tronco: dal cavallo al collo
    sh = cm(c["spalle_larghezza"]) / 2
    a_hip, b_hip = _ab(cm(c["fianchi"]), 1.35)
    a_w, b_w = _ab(cm(c["vita"]), 1.32)
    a_c, b_c = _ab(cm(c["torace"]), 1.42)
    a_n, b_n = _ab(cm(c["collo"]), 1.05)
    rings = [_ring(0, 0, 0.47 * H, a_hip * 0.92, b_hip * 0.9), _ring(0, 0, 0.52 * H, a_hip, b_hip),
             _ring(0, 0, 0.62 * H, a_w, b_w), _ring(0, 0, 0.70 * H, a_c * 0.98, b_c),
             _ring(0, 0, 0.75 * H, a_c, b_c * 0.98), _ring(0, 0, 0.785 * H, max(sh * 0.95, a_c), b_c * 0.85),
             _ring(0, 0, 0.805 * H, sh * 0.88, b_c * 0.7), _ring(0, 0, 0.82 * H, sh * 0.6, b_n * 1.5),
             _ring(0, 0, 0.835 * H, a_n * 1.15, b_n * 1.1), _ring(0, 0, 0.85 * H, a_n, b_n),
             _ring(0, 0, 0.87 * H, a_n * 0.95, b_n * 0.95)]
    parts.append(_loft(rings))
    # testa
    head = trimesh.creation.icosphere(subdivisions=3, radius=1.0)
    head.apply_scale([0.045 * H, 0.054 * H, 0.066 * H])
    head.apply_translation([0, -0.006 * H, 0.93 * H])
    parts.append((head.vertices, head.faces))
    # gambe
    a_t, b_t = _ab(cm(c["coscia"]), 1.05)
    a_k, b_k = _ab(cm(c["polpaccio"]) * 0.95, 1.1)
    a_ca, b_ca = _ab(cm(c["polpaccio"]), 1.0)
    a_an, b_an = _ab(cm(c["polpaccio"]) * 0.55, 1.1)
    for s in (-1, 1):
        x0 = s * max(a_hip * 0.48, a_t * 1.02)
        x1 = s * max(a_hip * 0.36, a_k * 1.3)
        lr = [_ring(x0, 0, 0.49 * H, a_t, b_t), _ring(x0 * 0.97, 0, 0.42 * H, a_t * 0.92, b_t * 0.92),
              _ring(x1, 0, 0.29 * H, a_k, b_k), _ring(x1, 0.005, 0.22 * H, a_ca, b_ca),
              _ring(x1, 0, 0.08 * H, a_an, b_an), _ring(x1, 0, 0.045 * H, a_an * 0.95, b_an * 0.95)]
        parts.append(_loft(lr))
        foot = trimesh.creation.box(extents=[0.055 * H, 0.15 * H, 0.045 * H])
        foot.apply_translation([x1, -0.035 * H, 0.0225 * H])
        parts.append((foot.vertices, foot.faces))
    # braccia (A-pose: leggermente aperte)
    a_u, b_u = _ab(cm(c["braccio"]), 1.0)
    a_f, b_f = _ab(cm(c["avambraccio"]), 1.15)
    a_wr, b_wr = _ab(cm(c["avambraccio"]) * 0.62, 1.3)
    for s in (-1, 1):
        top = np.array([s * (sh - a_u * 0.55), 0, 0.795 * H])
        bot = np.array([s * (sh + 0.10 * H), 0, 0.47 * H])

        def at(f):
            return top + (bot - top) * f
        ar = []
        for f, a, b in ((0.0, a_u * 1.1, b_u * 1.1), (0.15, a_u, b_u), (0.45, a_u * 0.85, b_u * 0.85),
                        (0.55, a_f, b_f), (0.8, a_f * 0.85, b_f * 0.85), (0.98, a_wr, b_wr)):
            p = at(f)
            ar.append(_ring(p[0], p[1], p[2], a, b))
        parts.append(_loft(ar))
        hand = trimesh.creation.icosphere(subdivisions=2, radius=1.0)
        hand.apply_scale([0.022 * H, 0.012 * H, 0.05 * H])
        p = at(1.07)
        hand.apply_translation(p)
        parts.append((hand.vertices, hand.faces))
    meshes = [trimesh.Trimesh(v, f, process=True) for v, f in parts]
    return trimesh.util.concatenate(meshes)


# rotazione di -90° attorno a X: (x, y, z) → (x, z, -y)
Z_UP_TO_Y_UP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)


def glb(mesh, color=(80, 220, 255)) -> bytes:
    import trimesh
    m = mesh.copy()
    m.apply_transform(Z_UP_TO_Y_UP)   # glTF ha l'asse Y in alto: il corpo sta in piedi nel visore
    m.visual = trimesh.visual.ColorVisuals(m, face_colors=np.tile([*color, 255], (len(m.faces), 1)))
    scene = trimesh.Scene()
    scene.add_geometry(m, node_name="corpo")
    return scene.export(file_type="glb")


def compare_png(now_mesh, target_mesh, labels=("Oggi", "Obiettivo"), notes: list[str] | None = None) -> bytes:
    """Fronte e lato, oggi e obiettivo, su fondo scuro in stile ologramma."""
    from PIL import Image, ImageDraw, ImageOps

    from ..cad.render import render_view
    W, Hh = 1200, 760
    img = Image.new("RGB", (W, Hh), (8, 14, 24))
    d = ImageDraw.Draw(img)
    from PIL import ImageFont
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 22)
        small = ImageFont.truetype("DejaVuSans.ttf", 16)
    except OSError:
        font = small = ImageFont.load_default()
    x = 20
    for mesh, lab, col in ((now_mesh, labels[0], (90, 200, 255)), (target_mesh, labels[1], (90, 255, 200))):
        meshes = [({"nome": lab}, mesh, col)]
        for view in ("Fronte", "Lato"):
            im, _ = render_view(meshes, view, (280, 640))
            # fondo bianco → trasparente sul blu notte, con un bagliore
            g = ImageOps.grayscale(im)
            mask = g.point(lambda v: 255 if v < 250 else 0)
            glow = Image.new("RGB", im.size, (8, 14, 24))
            glow.paste(im, (0, 0), mask)
            img.paste(glow, (x, 70))
            x += 290
        d.text((x - 560, 24), lab, fill=col, font=font)
        x += 10
    for k in range(70, Hh - 50, 5):
        d.line([(0, k), (W, k)], fill=(12, 20, 32))
    if notes:
        d.text((24, Hh - 38), " · ".join(notes)[:150], fill=(150, 190, 220), font=small)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
