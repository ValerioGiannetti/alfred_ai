"""Scansione 3D di una persona da un video a 360°: telefono fermo, la persona gira lentamente su sé stessa.

Metodo (CPU, nessuna GPU):
1. sagoma della persona in ogni fotogramma (rete U²-Net "human seg" con onnxruntime, se il modello c'è; altrimenti
   GrabCut di OpenCV, che va bene con uno sfondo semplice);
2. quanto ha girato e in che verso: il fotogramma più simile al primo chiude il giro, lo scorrimento orizzontale
   della superficie (correlazione di fase) dà il verso;
3. "visual hull": si scolpisce una griglia di voxel tenendo solo i punti che cadono dentro la sagoma in tutte le viste
   (proiezione ortografica: il telefono è a 2–3 m), poi marching cubes e lisciatura;
4. colori: ogni vertice prende il colore dal fotogramma che lo vede più di fronte.

Le proporzioni sono quelle vere (scala dall'altezza dichiarata); le concavità (es. tra le gambe se unite, sotto le
ascelle se le braccia toccano il busto) si perdono: per questo si chiede la posa ad A. Le circonferenze del visual hull
tendono a sovrastimare di qualche centimetro.

Per la modalità "alta qualità" lo stesso input (fotogrammi + altezza) va a un worker su GPU (vedi `gpu_worker/`).
"""
from __future__ import annotations

import base64
import io
import logging
import math
import os
from dataclasses import dataclass, field

import numpy as np

log = logging.getLogger(__name__)

SEG_MODEL = os.getenv("BODY_SEG_MODEL", "/opt/models/u2net_human_seg.onnx")
MIN_FRAMES = 12
MAX_FRAMES = 48


@dataclass
class Capture:
    frames: list[np.ndarray]          # RGB uint8
    height_cm: float
    masks: list[np.ndarray] = field(default_factory=list)


# ---------------------------------------------------------------- sagome

_session = None


def _u2net(img: np.ndarray) -> np.ndarray:
    global _session
    import onnxruntime as ort
    from PIL import Image
    if _session is None:
        _session = ort.InferenceSession(SEG_MODEL, providers=["CPUExecutionProvider"])
    h, w = img.shape[:2]
    x = np.asarray(Image.fromarray(img).resize((320, 320), Image.BILINEAR), dtype=np.float32) / 255.0
    x = (x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    out = _session.run(None, {_session.get_inputs()[0].name: x})[0][0, 0]
    out = (out - out.min()) / (out.max() - out.min() + 1e-8)
    m = np.asarray(Image.fromarray((out * 255).astype(np.uint8)).resize((w, h), Image.BILINEAR)) > 127
    return m


def _grabcut(img: np.ndarray) -> np.ndarray:
    import cv2
    h, w = img.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    rect = (int(w * 0.12), int(h * 0.02), int(w * 0.76), int(h * 0.96))
    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    cv2.grabCut(cv2.cvtColor(img, cv2.COLOR_RGB2BGR), mask, rect, bgd, fgd, 4, cv2.GC_INIT_WITH_RECT)
    return (mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)


def default_segmenter():
    """U²-Net se il modello c'è ed è leggibile, altrimenti GrabCut. Se U²-Net fallisce durante la scansione
    (file illeggibile, modello rotto, onnxruntime senza CPU provider) si passa a GrabCut invece di far fallire
    tutta la scansione."""
    if os.path.exists(SEG_MODEL) and not os.access(SEG_MODEL, os.R_OK):
        log.error("Modello di segmentazione %s presente ma NON leggibile (permessi): uso GrabCut. "
                  "Ricostruisci l'immagine (ADD --chmod=644) o correggi i permessi", SEG_MODEL)
        return _grabcut
    if os.path.exists(SEG_MODEL):
        try:
            import onnxruntime  # noqa: F401
        except ImportError:
            pass
        else:
            return _with_fallback
    log.warning("Modello di segmentazione %s assente: uso GrabCut (serve uno sfondo semplice)", SEG_MODEL)
    return _grabcut


_U2NET_BROKEN = False


def _with_fallback(img: np.ndarray) -> np.ndarray:
    global _U2NET_BROKEN
    if not _U2NET_BROKEN:
        try:
            return _u2net(img)
        except Exception:  # noqa: BLE001
            _U2NET_BROKEN = True
            log.exception("U²-Net non utilizzabile (%s): passo a GrabCut per questa e le prossime scansioni",
                          SEG_MODEL)
    return _grabcut(img)


def clean_mask(m: np.ndarray) -> np.ndarray:
    """Solo la regione più grande, buchi riempiti, bordi regolari."""
    from scipy import ndimage
    m = ndimage.binary_opening(m, iterations=1)
    lab, n = ndimage.label(m)
    if n == 0:
        return m
    sizes = ndimage.sum(m, lab, range(1, n + 1))
    m = lab == (int(np.argmax(sizes)) + 1)
    return ndimage.binary_fill_holes(ndimage.binary_closing(m, iterations=2))


# ---------------------------------------------------------------- giro e verso

def _bbox(m: np.ndarray):
    rows, cols = np.where(m)
    return rows.min(), rows.max(), cols.min(), cols.max()


def _axis_col(m: np.ndarray) -> float:
    """Colonna dell'asse di rotazione: baricentro della fascia del busto (dal 30 al 55 % dell'altezza)."""
    r0, r1, _, _ = _bbox(m)
    a, b = int(r0 + 0.30 * (r1 - r0)), int(r0 + 0.55 * (r1 - r0))
    cols = np.where(m[a:b])[1]
    return float(cols.mean())


def _descriptor(img: np.ndarray, m: np.ndarray) -> np.ndarray:
    from PIL import Image
    r0, r1, c0, c1 = _bbox(m)
    crop = (img * m[..., None])[r0:r1 + 1, c0:c1 + 1]
    d = np.asarray(Image.fromarray(crop.astype(np.uint8)).resize((24, 48)), dtype=np.float32) / 255
    return d.ravel() - d.mean()


def turn_length(frames, masks) -> float:
    """Quanti fotogrammi (anche frazionari) coprono un giro completo. Nell'ultimo 40 % si cerca il fotogramma più
    simile al primo: se è davvero simile (meno della metà della distanza tipica) il giro si è chiuso lì, e una
    parabola sui vicini stima il punto esatto tra due fotogrammi; altrimenti il giro non si è chiuso e valgono tutti."""
    n = len(frames)
    descs = [_descriptor(f, m) for f, m in zip(frames, masks)]
    d = np.array([np.linalg.norm(descs[0] - x) for x in descs])
    typical = float(np.median(d[1:]))
    lo = int(n * 0.6)
    i = lo + int(np.argmin(d[lo:]))
    if d[i] >= 0.5 * typical:
        return float(n)
    dl = d[i - 1]
    dr = d[i + 1] if i + 1 < n else d[1]          # un passo dopo la chiusura somiglia al secondo fotogramma
    den = dl - 2 * d[i] + dr
    delta = 0.5 * (dl - dr) / den if den > 1e-9 else 0.0
    return float(min(n, max(lo, i + float(np.clip(delta, -0.5, 0.5)))))


def turn_direction(frames, masks) -> int:
    """+1 se la superficie del busto scorre verso destra nell'immagine, −1 se verso sinistra."""
    import cv2
    shifts = []
    for i in range(len(frames) - 1):
        a, b = frames[i], frames[i + 1]
        m = masks[i]
        r0, r1, c0, c1 = _bbox(m)
        ra, rb = int(r0 + 0.3 * (r1 - r0)), int(r0 + 0.55 * (r1 - r0))
        ax = int(_axis_col(m))
        half = max(4, int(0.18 * (c1 - c0)))
        ga = cv2.cvtColor(a[ra:rb, ax - half:ax + half], cv2.COLOR_RGB2GRAY).astype(np.float32)
        gb = cv2.cvtColor(b[ra:rb, ax - half:ax + half], cv2.COLOR_RGB2GRAY).astype(np.float32)
        if ga.shape != gb.shape or ga.size == 0:
            continue
        (dx, _), resp = cv2.phaseCorrelate(ga, gb)
        if resp > 0.05 and abs(dx) < half:
            shifts.append(dx)
    if not shifts:
        return 1
    return 1 if float(np.median(shifts)) >= 0 else -1


# ---------------------------------------------------------------- visual hull

def carve(masks, angles, height_m: float, voxel: float = 0.012):
    """Griglia di voxel nel sistema del corpo (x destra, y avanti→dietro, z in alto); ogni vista guarda lungo +y
    dopo aver ruotato il corpo di angles[i] attorno a z. Ritorna (occupazione, origine, passo)."""
    half_w = 0.55
    nx = ny = int(2 * half_w / voxel)
    nz = int(height_m * 1.04 / voxel)
    xs = (np.arange(nx) + 0.5) * voxel - half_w
    ys = (np.arange(ny) + 0.5) * voxel - half_w
    zs = (np.arange(nz) + 0.5) * voxel
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    occ = np.ones((nx, ny, nz), dtype=bool)
    for m, phi in zip(masks, angles):
        r0, r1, _, _ = _bbox(m)
        px_per_m = (r1 - r0) / height_m
        axis = _axis_col(m)
        u = np.cos(phi) * X - np.sin(phi) * Y                      # coordinata orizzontale nella vista (m)
        cols = np.round(axis + u * px_per_m).astype(int)
        rows = np.round(r1 - zs * px_per_m).astype(int)              # i piedi sono la riga più bassa
        inside_c = (cols >= 0) & (cols < m.shape[1])
        cols_c = np.clip(cols, 0, m.shape[1] - 1)
        inside_r = (rows >= 0) & (rows < m.shape[0])
        rows_c = np.clip(rows, 0, m.shape[0] - 1)
        sil = m[rows_c][:, cols_c]                                   # (nz, nx, ny)
        sil = sil & inside_r[:, None, None] & inside_c[None]
        occ &= sil.transpose(1, 2, 0)
    return occ, np.array([-half_w, -half_w, 0.0]), voxel


def hull_mesh(occ, origin, step, smooth: int = 8):
    import trimesh
    from scipy import ndimage
    from skimage import measure
    vol = ndimage.gaussian_filter(occ.astype(np.float32), 1.0)
    vol = np.pad(vol, 1)
    verts, faces, _, _ = measure.marching_cubes(vol, 0.5)
    verts = (verts - 1) * step + origin + step / 2
    m = trimesh.Trimesh(verts, faces[:, ::-1], process=True)
    parts = m.split(only_watertight=False)
    if len(parts) > 1:
        m = max(parts, key=lambda p: len(p.faces))
    trimesh.smoothing.filter_taubin(m, iterations=smooth)
    if len(m.faces) > 60000:
        try:
            m = m.simplify_quadric_decimation(face_count=60000)
        except Exception:                                            # pacchetto di semplificazione assente
            pass
    m.fix_normals()
    return m


def colorize(mesh, frames, masks, angles, height_m: float) -> np.ndarray:
    """Colore per vertice dal fotogramma che vede il vertice più di fronte (vista lungo +y, corpo ruotato)."""
    V, Nn = mesh.vertices, mesh.vertex_normals
    best = np.full(len(V), -2.0)
    colors = np.zeros((len(V), 3), dtype=np.uint8)
    for img, m, phi in zip(frames, masks, angles):
        c, s = math.cos(phi), math.sin(phi)
        # normale ruotata; la camera è in −y e guarda +y: un vertice è "di fronte" se la normale ha y negativa
        ny_rot = s * Nn[:, 0] + c * Nn[:, 1]
        facing = -ny_rot
        r0, r1, _, _ = _bbox(m)
        ppm = (r1 - r0) / height_m
        axis = _axis_col(m)
        u = c * V[:, 0] - s * V[:, 1]
        cols = np.clip(np.round(axis + u * ppm).astype(int), 0, img.shape[1] - 1)
        rows = np.clip(np.round(r1 - V[:, 2] * ppm).astype(int), 0, img.shape[0] - 1)
        ok = (facing > best) & m[rows, cols]
        colors[ok] = img[rows[ok], cols[ok]]
        best = np.where(ok, facing, best)
    return colors


def _inside(pt, poly: np.ndarray) -> bool:
    x, y = pt
    xs, ys = poly[:, 0], poly[:, 1]
    x2, y2 = np.roll(xs, -1), np.roll(ys, -1)
    cross = ((ys > y) != (y2 > y)) & (x < (x2 - xs) * (y - ys) / (y2 - ys + 1e-12) + xs)
    return bool(cross.sum() % 2)


def section_circumference(mesh, z: float) -> float | None:
    """Perimetro (cm) della sezione orizzontale alla quota z che contiene l'asse del corpo (il busto, non le
    braccia); se nessuna lo contiene (es. tra le gambe), la più lunga."""
    s = mesh.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
    if s is None:
        return None
    loops = [np.asarray(p)[:, :2] for p in s.discrete if len(p) > 3]
    if not loops:
        return None

    def length(p):
        return float(np.linalg.norm(np.diff(np.vstack([p, p[:1]]), axis=0), axis=1).sum())
    central = [length(p) for p in loops if _inside((0.0, 0.0), p)]
    best = max(central) if central else max(length(p) for p in loops)
    return round(best * 100, 1)


def reconstruct(frames: list[np.ndarray], height_cm: float, segment=None, voxel: float = 0.012) -> dict:
    """Dai fotogrammi alla mesh colorata (metri, z in alto, fronte verso −y) + informazioni sulla ripresa."""
    if len(frames) < MIN_FRAMES:
        raise ValueError(f"Servono almeno {MIN_FRAMES} fotogrammi di un giro completo")
    frames = frames[:MAX_FRAMES]
    seg = segment or default_segmenter()
    masks = []
    for f in frames:
        m = clean_mask(seg(f))
        if m.sum() < 0.02 * m.size:
            raise ValueError("In alcuni fotogrammi non trovo la persona: inquadrala intera, dalla testa ai piedi")
        r0, r1, _, _ = _bbox(m)
        if r0 <= 1 or r1 >= m.shape[0] - 2:
            raise ValueError("La persona esce dall'inquadratura: allontana il telefono, devono vedersi testa e piedi")
        masks.append(m)
    turn = turn_length(frames, masks)
    n = min(len(frames), math.ceil(turn - 0.5))        # fotogrammi dentro il giro (l'ultimo non ripete il primo)
    direction = turn_direction(frames[:n], masks[:n])
    # verso: se la superficie davanti scorre verso destra (+u) il corpo ruota di +φ attorno a z (antiorario dall'alto)
    angles = [direction * 2 * math.pi * i / turn for i in range(n)]
    H = height_cm / 100
    occ, origin, step = carve(masks[:n], angles, H, voxel)
    if occ.sum() < 1000:
        raise ValueError("Ricostruzione vuota: la persona deve restare al centro e girare sul posto")
    mesh = hull_mesh(occ, origin, step)
    colors = colorize(mesh, frames[:n], masks[:n], angles, H)
    zmax = mesh.bounds[1][2]
    circ = {k: section_circumference(mesh, f * zmax) for k, f in
            (("vita", 0.62), ("fianchi", 0.52))}       # torace e cosce si fondono con braccia/altra gamba
    info = {"fotogrammi": len(frames), "fotogrammi_del_giro": n, "verso": "antiorario" if direction > 0 else "orario",
            "altezza_ricostruita_cm": round(float(zmax) * 100, 1),
            "circonferenze_sagoma_cm": {k: v for k, v in circ.items() if v},
            "nota": "circonferenze dalla sagoma 3D: tendono a sovrastimare di qualche cm, valgono le misure col metro"}
    return {"mesh": mesh, "colors": colors, "info": info}


# ---------------------------------------------------------------- obiettivo e file

def morph_to_target(mesh, c_now: dict, c_target: dict):
    """Applica alla mesh reale gli stessi rapporti di circonferenza del manichino (oggi → obiettivo), fascia per
    fascia: busto e gambe attorno al loro centro, braccia attorno al loro asse."""
    V = mesh.vertices.copy()
    H = V[:, 2].max()

    def ratio(key):
        return c_target.get(key, c_now[key]) / c_now[key] if c_now.get(key) else 1.0
    torso_lv = [(0.47, ratio("fianchi")), (0.52, ratio("fianchi")), (0.62, ratio("vita")),
                (0.72, ratio("torace")), (0.80, ratio("torace")), (0.85, ratio("collo")), (0.88, 1.0)]
    leg_lv = [(0.0, 1.0), (0.08, ratio("polpaccio")), (0.22, ratio("polpaccio")), (0.42, ratio("coscia")),
              (0.47, ratio("coscia"))]
    r_arm = ratio("braccio")
    bins = np.floor(V[:, 2] / 0.02).astype(int)
    for b in np.unique(bins):
        idx = np.where(bins == b)[0]
        f = (b + 0.5) * 0.02 / H
        if f > 0.88:
            continue
        x = V[idx, 0]
        order = np.argsort(x)
        xs = x[order]
        cuts = np.where(np.diff(xs) > 0.025)[0]
        groups = np.split(order, cuts + 1)
        for g in groups:
            gi = idx[g]
            cx, cy = V[gi, 0].mean(), V[gi, 1].mean()
            central = V[gi, 0].min() <= 0 <= V[gi, 0].max() or len(groups) == 1
            if f >= 0.47:
                r = float(np.interp(f, *zip(*torso_lv))) if central else r_arm
            else:
                r = float(np.interp(f, *zip(*leg_lv)))
            V[gi, 0] = cx + (V[gi, 0] - cx) * r
            V[gi, 1] = cy + (V[gi, 1] - cy) * r
    out = mesh.copy()
    out.vertices = V
    return out


def glb_colored(mesh, colors: np.ndarray) -> bytes:
    import trimesh

    from .avatar import Z_UP_TO_Y_UP
    m = mesh.copy()
    m.apply_transform(Z_UP_TO_Y_UP)
    m.visual = trimesh.visual.ColorVisuals(m, vertex_colors=np.hstack([colors, np.full((len(colors), 1), 255)]))
    scene = trimesh.Scene()
    scene.add_geometry(m, node_name="io")
    return scene.export(file_type="glb")


def decode_frames(items: list[str], max_side: int = 720) -> list[np.ndarray]:
    """JPEG in base64 → RGB, lato lungo ridotto; i metadati si perdono nella decodifica."""
    from PIL import Image, ImageOps
    out = []
    for b in items[:MAX_FRAMES]:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(base64.b64decode(b)))).convert("RGB")
        im.thumbnail((max_side, max_side))
        out.append(np.asarray(im))
    shapes = {f.shape for f in out}
    if len(shapes) > 1:
        raise ValueError("I fotogrammi hanno dimensioni diverse")
    return out


def frame_jpeg(img: np.ndarray, quality: int = 85) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, "JPEG", quality=quality)
    return buf.getvalue()
