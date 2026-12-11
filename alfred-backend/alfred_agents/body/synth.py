"""Video sintetico per prove e collaudo: il manichino (con un segno rosso) gira davanti a una camera ortografica."""
import math, numpy as np, trimesh
from PIL import Image, ImageDraw
from alfred_agents.body import avatar

def person(h=178):
    c = avatar.circumferences("m", h, 80, 18, 88, 38, None)
    m = avatar.body_mesh(h, c, "m")
    mark = trimesh.creation.icosphere(subdivisions=2, radius=0.05)
    mark.apply_translation([0.10, -0.12, 0.72 * h / 100])
    return m, mark

def frames(n=32, turns=1.0, sign=1, size=(360, 640), h=178, bg=(235, 235, 230)):
    body, mark = person(h)
    out = []
    W, Hh = size
    ppm = Hh * 0.85 / (h / 100)
    for i in range(int(n * turns) if turns >= 1 else n):
        psi = sign * 2 * math.pi * i / n
        R = trimesh.transformations.rotation_matrix(psi, [0, 0, 1])
        img = Image.new("RGB", size, bg); d = ImageDraw.Draw(img)
        tris = []
        for mesh, base in ((body, None), (mark, (220, 30, 30))):
            V0 = mesh.vertices
            V = trimesh.transform_points(V0, R)
            N = mesh.face_normals @ R[:3, :3].T
            for fi, f in enumerate(mesh.faces):
                p = V[f]
                shade = max(0.25, -N[fi][1])
                if base is None:
                    q = V0[f].mean(0)                 # trama a scacchi nel sistema del corpo
                    k = (int((q[0] + 1) / 0.06) + int(q[2] / 0.06) + int((q[1] + 1) / 0.06)) % 2
                    col = (90, 140, 200) if k else (200, 170, 120)
                else:
                    col = base
                col = tuple(int(c * shade) for c in col)
                pts = [(W / 2 + x * ppm, Hh * 0.95 - z * ppm) for x, _, z in p]
                tris.append((p[:, 1].mean(), pts, col))
        for _, pts, col in sorted(tris, key=lambda t: -t[0]):
            d.polygon(pts, fill=col)
        out.append(np.asarray(img))
    return out

def seg(bg=(235, 235, 230)):
    return lambda img: np.abs(img.astype(int) - bg).sum(-1) > 30
