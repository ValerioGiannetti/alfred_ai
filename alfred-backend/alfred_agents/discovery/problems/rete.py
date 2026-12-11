"""Rete di ordinamento con meno comparatori: verificata su tutti i 2^n ingressi di 0 e 1 (principio 0-1).

Valori ottimi noti (numero di comparatori): n=8 → 19, n=9 → 25, n=10 → 29, n=11 → 35, n=12 → 39.
"""
from __future__ import annotations

import numpy as np

from . import Eval, Problem

OPTIMAL = {6: 12, 7: 16, 8: 19, 9: 25, 10: 29, 11: 35, 12: 39}


def describe(p: dict) -> str:
    n = p["n"]
    opt = OPTIMAL.get(n)
    return (f"Trova una RETE DI ORDINAMENTO per {n} ingressi con il MINOR numero di comparatori (a parità, la "
            f"minore profondità).\n`solve()` restituisce la lista dei comparatori [i, j] con 0 ≤ i < j < {n}, "
            f"applicati in ordine: dopo ogni comparatore il valore minore sta in i.\n"
            f"Verifica: la rete deve ordinare tutti i 2^{n} vettori di 0 e 1 (per il principio 0-1 allora ordina "
            f"qualsiasi ingresso). Punteggio = 100 − comparatori − 0,1 × profondità se ordina tutto; altrimenti "
            f"negativo, in base a quanti ingressi restano disordinati."
            + (f" Il minimo noto è {opt} comparatori." if opt else "")
            + " Idee: costruzioni classiche (Batcher, Green per n=16 e sottoreti), prefissi fissi + ricerca, "
              "eliminazione di comparatori ridondanti verificando con numpy.")


def initial(p: dict) -> str:
    return f'''N = {p["n"]}


def solve():
    # ordinamento a bolle come rete: corretto ma lunghissimo
    out = []
    for k in range(N - 1, 0, -1):
        for i in range(k):
            out.append([i, i + 1])
    return out
'''


def evaluate(res, p: dict) -> Eval:
    n = int(p["n"])
    if not isinstance(res, list) or not res or len(res) > 400:
        return Eval(-1000, False, feedback="serve una lista di comparatori [i, j] (al massimo 400)")
    comps = []
    for c in res:
        try:
            i, j = int(c[0]), int(c[1])
        except (TypeError, ValueError, IndexError):
            return Eval(-1000, False, feedback="ogni comparatore è [i, j] con interi")
        if not 0 <= i < j < n:
            return Eval(-1000, False, feedback=f"comparatore {c} non valido: serve 0 ≤ i < j < {n}")
        comps.append((i, j))
    x = ((np.arange(2 ** n)[:, None] >> np.arange(n)[None, :]) & 1).astype(np.int8)
    for i, j in comps:
        a, b = x[:, i].copy(), x[:, j].copy()
        x[:, i] = np.minimum(a, b)
        x[:, j] = np.maximum(a, b)
    unsorted = int((np.diff(x, axis=1) < 0).any(axis=1).sum())
    # profondità: livelli in cui i comparatori non condividono fili
    level = [0] * n
    depth = 0
    for i, j in comps:
        lv = max(level[i], level[j]) + 1
        level[i] = level[j] = lv
        depth = max(depth, lv)
    m = {"comparatori": len(comps), "profondita": depth, "ingressi_non_ordinati": unsorted,
         "ottimo_noto": OPTIMAL.get(n)}
    if unsorted:
        return Eval(-100 * unsorted / 2 ** n - 1, False, m,
                    f"non ordina {unsorted} ingressi su {2 ** n}: aggiungi o correggi comparatori")
    opt = OPTIMAL.get(n)
    return Eval(100 - len(comps) - 0.1 * depth, True, m,
                f"valida: {len(comps)} comparatori, profondità {depth}" + (f" (ottimo noto {opt})" if opt else ""))


PROBLEM = Problem(
    id="rete", domain="informatica", title="Rete di ordinamento minima",
    summary="rete di comparatori che ordina n valori con il minimo numero di comparatori, verificata su tutti i "
            "2^n ingressi binari",
    params={"n": 10}, bounds={"n": (4, 16)}, describe=describe, initial=initial, evaluate=evaluate,
    reference=lambda p: {"ottimo_noto": OPTIMAL.get(p["n"])}, timeout=20,
)
