"""Filtro passa-basso LC passivo tra 50 Ω e 50 Ω, con valori della serie E24: meno componenti possibile.

Il candidato descrive la scala: rami in serie e in parallelo, con induttori e condensatori, anche risonatori (le
"trappole" dei filtri ellittici). Il verificatore calcola la risposta con le matrici ABCD su una griglia di
frequenze e controlla la maschera: ondulazione in banda passante e attenuazione in banda oscura. Una Chebyshev
"da manuale" che rispetta la maschera predefinita ha 5 componenti; un'ellittica può farcela con meno.
"""
from __future__ import annotations

import io
import math

import numpy as np

from . import Eval, Problem

E24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5,
       8.2, 9.1]
KINDS = {"L_serie": 1, "C_parallelo": 1, "LC_parallelo_in_serie": 2, "LC_serie_a_massa": 2}


def is_e24(v: float) -> bool:
    if v <= 0:
        return False
    e = math.floor(math.log10(v))
    m = v / 10 ** e
    return any(abs(m - x) / x < 0.005 for x in E24) or abs(m - 10) < 0.05


def describe(p: dict) -> str:
    return (
        f"Progetta un FILTRO PASSA-BASSO LC passivo tra sorgente da {p['R']:g} Ω e carico da {p['R']:g} Ω, con il "
        f"MINOR NUMERO di componenti.\nMaschera: ondulazione in banda passante ≤ {p['ripple_db']:g} dB fino a "
        f"{p['fp_mhz']:g} MHz (rispetto al massimo teorico, cioè la perdita di inserzione deve stare tra 0 e "
        f"{p['ripple_db']:g} dB); attenuazione ≥ {p['att_db']:g} dB da {p['fs_mhz']:g} MHz a "
        f"{10 * p['fs_mhz']:g} MHz.\n"
        "`solve()` restituisce la lista dei rami dalla sorgente al carico, ognuno un dizionario:\n"
        "- {\"tipo\": \"L_serie\", \"L\": henry} induttore in serie;\n"
        "- {\"tipo\": \"C_parallelo\", \"C\": farad} condensatore verso massa;\n"
        "- {\"tipo\": \"LC_parallelo_in_serie\", \"L\": …, \"C\": …} risonatore parallelo in serie (polo di "
        "attenuazione);\n"
        "- {\"tipo\": \"LC_serie_a_massa\", \"L\": …, \"C\": …} risonatore serie verso massa (trappola).\n"
        "Tutti i valori devono essere della SERIE E24 (1,0 1,1 1,2 1,3 1,5 1,6 1,8 2,0 2,2 2,4 2,7 3,0 3,3 3,6 3,9 "
        "4,3 4,7 5,1 5,6 6,2 6,8 7,5 8,2 9,1 × 10^k). Punteggio (se la maschera è rispettata) = 100 − 10 × numero di "
        "componenti + margine (dB) sulla maschera, massimo 5; altrimenti negativo.\n"
        "Idee: prototipi Chebyshev o ellittici (Cauer) normalizzati, denormalizzati a R e alla frequenza, poi "
        "arrotondati a E24 e ritoccati con una piccola ricerca locale (puoi calcolare tu la risposta con numpy per "
        "scegliere i valori).")


def initial(p: dict) -> str:
    return f'''import math

R = {p["R"]}
FC = {p["fp_mhz"]} * 1e6 * 1.15
E24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5,
       8.2, 9.1]


def e24(v):
    e = math.floor(math.log10(v))
    m = v / 10 ** e
    best = min(E24 + [10.0], key=lambda x: abs(math.log(m / x)))
    return best * 10 ** e


def solve():
    # Chebyshev 0,5 dB del 7° ordine, prima C a massa (punto di partenza robusto, ma con troppi componenti)
    g = [1.7372, 1.2583, 2.6381, 1.3444, 2.6381, 1.2583, 1.7372]
    w = 2 * math.pi * FC
    out = []
    for i, gi in enumerate(g):
        if i % 2 == 0:
            out.append({{"tipo": "C_parallelo", "C": e24(gi / (R * w))}})
        else:
            out.append({{"tipo": "L_serie", "L": e24(gi * R / w)}})
    return out
'''


def response(net: list[dict], R: float, f: np.ndarray) -> np.ndarray:
    """Perdita di inserzione in dB (≥ 0 per una rete passiva adattata) alle frequenze f."""
    w = 2 * np.pi * f
    s = 1j * w
    A = np.ones_like(s)
    B = np.zeros_like(s)
    C = np.zeros_like(s)
    D = np.ones_like(s)
    for br in net:
        t = br["tipo"]
        if t == "L_serie":
            Z = s * br["L"]
            a, b, c, d = 1, Z, 0, 1
        elif t == "C_parallelo":
            Y = s * br["C"]
            a, b, c, d = 1, 0, Y, 1
        elif t == "LC_parallelo_in_serie":
            Z = 1 / (1 / (s * br["L"]) + s * br["C"])
            a, b, c, d = 1, Z, 0, 1
        else:   # LC_serie_a_massa
            Y = 1 / (s * br["L"] + 1 / (s * br["C"]))
            a, b, c, d = 1, 0, Y, 1
        A, B, C, D = A * a + B * c, A * b + B * d, C * a + D * c, C * b + D * d
    # S21 tra due resistenze uguali R
    s21 = 2 / (A + B / R + C * R + D)
    return -20 * np.log10(np.maximum(np.abs(s21), 1e-300))


def evaluate(res, p: dict) -> Eval:
    if not isinstance(res, list) or not res:
        return Eval(-1000, False, feedback="serve una lista di rami")
    net, n_comp, bad = [], 0, []
    for i, br in enumerate(res[:20]):
        if not isinstance(br, dict) or br.get("tipo") not in KINDS:
            return Eval(-1000, False, feedback=f"ramo {i}: tipo non valido (usa {', '.join(KINDS)})")
        b = {"tipo": br["tipo"]}
        for k in ("L", "C"):
            if k in br or (k == "L" and br["tipo"] != "C_parallelo") or (k == "C" and br["tipo"] != "L_serie"):
                try:
                    v = float(br[k])
                except (KeyError, TypeError, ValueError):
                    return Eval(-1000, False, feedback=f"ramo {i}: manca il valore {k}")
                if not 1e-15 < v < 1:
                    return Eval(-1000, False, feedback=f"ramo {i}: valore {k}={v} fuori scala")
                if not is_e24(v):
                    bad.append(f"ramo {i} {k}={v:.3g}")
                b[k] = v
        net.append(b)
        n_comp += KINDS[br["tipo"]]
    R, fp, fs = float(p["R"]), float(p["fp_mhz"]) * 1e6, float(p["fs_mhz"]) * 1e6
    fpass = np.linspace(fp / 200, fp, 400)
    fstop = np.geomspace(fs, 10 * fs, 400)
    il_p = response(net, R, fpass)
    il_s = response(net, R, fstop)
    ripple = float(il_p.max() - min(0.0, il_p.min()))
    att = float(il_s.min())
    m = {"componenti": n_comp, "ondulazione_db": round(ripple, 3), "attenuazione_min_db": round(att, 2),
         "valori_fuori_E24": len(bad)}
    viol = 0.0
    notes = []
    if bad:
        viol += len(bad)
        notes.append("valori non E24: " + ", ".join(bad[:4]))
    if ripple > p["ripple_db"]:
        viol += (ripple - p["ripple_db"]) / p["ripple_db"]
        notes.append(f"ondulazione {ripple:.2f} dB > {p['ripple_db']:g}")
    if att < p["att_db"]:
        viol += (p["att_db"] - att) / 10
        f_bad = float(fstop[int(np.argmin(il_s))]) / 1e6
        notes.append(f"attenuazione {att:.1f} dB < {p['att_db']:g} (peggiore a {f_bad:.2f} MHz)")
    if viol:
        return Eval(-viol - 0.1 * n_comp, False, m, "maschera non rispettata: " + "; ".join(notes))
    margin = min((p["ripple_db"] - ripple) / p["ripple_db"] * 5, (att - p["att_db"]), 5.0)
    return Eval(100 - 10 * n_comp + max(0.0, margin), True, m,
                f"valido: {n_comp} componenti, ondulazione {ripple:.2f} dB, attenuazione minima {att:.1f} dB")


def artifacts(res, p: dict) -> dict[str, bytes]:
    from PIL import Image, ImageDraw
    R = float(p["R"])
    f = np.geomspace(float(p["fp_mhz"]) * 1e6 / 50, float(p["fs_mhz"]) * 1e6 * 10, 600)
    il = response([dict(b) for b in res], R, f)
    W, H, x0, y0 = 900, 500, 70, 30
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    lo, hi = math.log10(f[0]), math.log10(f[-1])
    ymax = max(80.0, float(p["att_db"]) + 20)

    def X(fr):
        return x0 + (math.log10(fr) - lo) / (hi - lo) * (W - x0 - 20)

    def Y(db):
        return y0 + min(db, ymax) / ymax * (H - y0 - 50)
    d.rectangle([x0, y0, W - 20, H - 50], outline=(160, 160, 160))
    fp, fs = float(p["fp_mhz"]) * 1e6, float(p["fs_mhz"]) * 1e6
    d.rectangle([X(f[0]), Y(float(p["ripple_db"])), X(fp), Y(ymax)], fill=(250, 225, 210))
    d.rectangle([X(fs), Y(0), X(f[-1]), Y(float(p["att_db"]))], fill=(250, 225, 210))
    pts = [(X(fr), Y(v)) for fr, v in zip(f, il)]
    d.line(pts, fill=(232, 119, 46), width=3)
    d.text((x0, 8), "Perdita di inserzione (dB, verso il basso) · zone rosate = vietate", fill=(43, 43, 43))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return {"risposta.png": buf.getvalue()}


PROBLEM = Problem(
    id="filtro", domain="elettrica", title="Filtro passa-basso LC con meno componenti (E24)",
    summary="scala LC tra 50 Ω che rispetta una maschera di ondulazione e attenuazione con valori E24 e il minor "
            "numero di componenti (Chebyshev, ellittici, trappole)",
    params={"R": 50.0, "fp_mhz": 1.0, "fs_mhz": 2.5, "ripple_db": 0.5, "att_db": 40.0},
    bounds={"R": (10.0, 600.0), "fp_mhz": (0.001, 1000.0), "fs_mhz": (0.0015, 5000.0), "ripple_db": (0.05, 3.0),
            "att_db": (10.0, 100.0)},
    describe=describe, initial=initial, evaluate=evaluate, artifacts=artifacts,
    reference=lambda p: {"chebyshev_manuale": "5 componenti per la maschera predefinita"}, timeout=20,
)
