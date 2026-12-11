"""Taratura: n cerchi in un quadrato unitario, massima somma dei raggi (problema usato da AlphaEvolve).

Per n=26 il record pubblicato da AlphaEvolve è circa 2,635 (prima 2,634): se il motore ci arriva vicino, funziona.
"""
from __future__ import annotations

import io
import math

from . import Eval, Problem

KNOWN = {26: 2.635, 32: 2.937}
TOL = 1e-9


def describe(p: dict) -> str:
    n = p["n"]
    return (f"Disponi {n} cerchi dentro il quadrato unitario [0,1]×[0,1] senza sovrapposizioni, in modo da rendere "
            f"MASSIMA la somma dei raggi.\n"
            f"`solve()` restituisce una lista di {n} terne [x, y, r] (centro e raggio, r > 0).\n"
            f"Verifica: ogni cerchio interamente dentro il quadrato e nessuna coppia sovrapposta (tolleranza 1e-9). "
            f"Punteggio = somma dei raggi; una soluzione non valida vale meno di qualsiasi soluzione valida.\n"
            f"Suggerimento: costruisci una disposizione e poi ottimizzala numericamente (con numpy: discesa del "
            f"gradiente con penalità, o scipy-like a mano); alla fine RIDUCI leggermente i raggi per garantire la "
            f"validità. Il limite di tempo è di {int(PROBLEM.timeout)} s di CPU.")


def initial(p: dict) -> str:
    return f'''import math

N = {p["n"]}


def solve():
    # partenza semplice: griglia regolare con raggi uguali
    k = math.ceil(math.sqrt(N))
    r = 0.5 / k
    out = []
    for i in range(N):
        row, col = divmod(i, k)
        out.append([r + 2 * r * col, r + 2 * r * row, r * 0.999])
    return out
'''


def evaluate(res, p: dict) -> Eval:
    n = p["n"]
    if not isinstance(res, list) or len(res) != n:
        return Eval(-1000, False, feedback=f"servono esattamente {n} terne [x, y, r]")
    try:
        c = [(float(a[0]), float(a[1]), float(a[2])) for a in res]
    except (TypeError, ValueError, IndexError):
        return Eval(-1000, False, feedback="ogni elemento deve essere [x, y, r] numerico")
    bad_r = sum(1 for _, _, r in c if r <= 0)
    worst, outside, overlap = 0.0, 0, 0
    for x, y, r in c:
        v = max(r - x, x + r - 1, r - y, y + r - 1)
        if v > TOL:
            outside += 1
            worst = max(worst, v)
    for i in range(n):
        xi, yi, ri = c[i]
        for j in range(i + 1, n):
            xj, yj, rj = c[j]
            v = ri + rj - math.hypot(xi - xj, yi - yj)
            if v > TOL:
                overlap += 1
                worst = max(worst, v)
    total = sum(r for _, _, r in c)
    m = {"somma_raggi": round(total, 6), "fuori": outside, "sovrapposti": overlap, "raggi_non_positivi": bad_r,
         "violazione_max": round(worst, 6)}
    if bad_r or outside or overlap:
        return Eval(-100 * worst - outside - overlap - bad_r, False, m,
                    f"non valida: {outside} cerchi escono dal quadrato, {overlap} coppie sovrapposte, violazione "
                    f"massima {worst:.2e}. Riduci i raggi o sposta i centri.")
    ref = KNOWN.get(n)
    gap = f" (record noto ≈ {ref})" if ref else ""
    return Eval(total, True, m, f"valida: somma dei raggi {total:.6f}{gap}")


def artifacts(res, p: dict) -> dict[str, bytes]:
    from PIL import Image, ImageDraw
    S = 900
    img = Image.new("RGB", (S + 40, S + 40), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([20, 20, 20 + S, 20 + S], outline=(43, 43, 43), width=2)
    for x, y, r in res:
        cx, cy, rr = 20 + x * S, 20 + (1 - y) * S, r * S
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=(232, 119, 46), outline=(140, 70, 25), width=2)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return {"soluzione.png": buf.getvalue()}


PROBLEM = Problem(
    id="cerchi", domain="matematica", title="Cerchi nel quadrato (taratura)",
    summary="n cerchi nel quadrato unitario, massima somma dei raggi: banco di prova usato da AlphaEvolve",
    params={"n": 26}, bounds={"n": (5, 40)}, describe=describe, initial=initial, evaluate=evaluate,
    artifacts=artifacts, reference=lambda p: {"record_noto": KNOWN.get(p["n"])}, timeout=30,
)
