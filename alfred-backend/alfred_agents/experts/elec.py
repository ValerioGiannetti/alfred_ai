"""Calcoli verificati per l'ingegnere elettrico: risolutore di circuiti (analisi nodale modificata, DC e AC),
serie E dei componenti, formule di uso quotidiano (LED, partitori, cavi, batterie, regolatori, convertitori).

Netlist (una riga per componente, stile SPICE semplificato, valori con suffissi p n u µ m k M G):
    R1 in out 10k
    C1 out 0 100n
    L1 a b 4.7u
    V1 in 0 DC 5          (generatore di tensione; "AC 1" per l'analisi in frequenza; "DC 5 AC 1" entrambe)
    I1 0 n1 DC 2m         (generatore di corrente: la corrente entra nel secondo nodo)
    E1 out 0 p n 100k     (generatore di tensione comandato: V(out)-V(0) = guadagno·(V(p)-V(n)); op-amp ideale)
Il nodo "0" (o "gnd") è la massa.
"""
from __future__ import annotations

import math
import re

import numpy as np

SUFFIX = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6, "meg": 1e6,
          "G": 1e9}
E_SERIES = {
    "E6": [1.0, 1.5, 2.2, 3.3, 4.7, 6.8],
    "E12": [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2],
    "E24": [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8,
            7.5, 8.2, 9.1],
    "E96": [round(10 ** (k / 96), 2) for k in range(96)],
}
# correzioni note della E96 rispetto all'arrotondamento puro
E_SERIES["E96"] = [1.00, 1.02, 1.05, 1.07, 1.10, 1.13, 1.15, 1.18, 1.21, 1.24, 1.27, 1.30, 1.33, 1.37, 1.40, 1.43,
                   1.47, 1.50, 1.54, 1.58, 1.62, 1.65, 1.69, 1.74, 1.78, 1.82, 1.87, 1.91, 1.96, 2.00, 2.05, 2.10,
                   2.15, 2.21, 2.26, 2.32, 2.37, 2.43, 2.49, 2.55, 2.61, 2.67, 2.74, 2.80, 2.87, 2.94, 3.01, 3.09,
                   3.16, 3.24, 3.32, 3.40, 3.48, 3.57, 3.65, 3.74, 3.83, 3.92, 4.02, 4.12, 4.22, 4.32, 4.42, 4.53,
                   4.64, 4.75, 4.87, 4.99, 5.11, 5.23, 5.36, 5.49, 5.62, 5.76, 5.90, 6.04, 6.19, 6.34, 6.49, 6.65,
                   6.81, 6.98, 7.15, 7.32, 7.50, 7.68, 7.87, 8.06, 8.25, 8.45, 8.66, 8.87, 9.09, 9.31, 9.53, 9.76]
RESISTIVITY = {"rame": 0.0175, "alluminio": 0.0283}      # Ω·mm²/m a 20 °C


def value(s: str | float) -> float:
    if isinstance(s, (int, float)):
        return float(s)
    t = s.strip().replace(",", ".")
    m = re.fullmatch(r"([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*(meg|[pnuµmkKMG])?\s*[a-zA-ZΩ]*", t)
    if not m:
        raise ValueError(f"valore non leggibile: {s!r}")
    return float(m.group(1)) * SUFFIX.get(m.group(2) or "", 1.0)


def nearest_e(v: float, series: str = "E24") -> dict:
    if v <= 0:
        raise ValueError("serve un valore positivo")
    s = E_SERIES[series]
    e = math.floor(math.log10(v))
    cands = [x * 10 ** k for k in (e - 1, e, e + 1) for x in s]
    below = max(c for c in cands if c <= v * (1 + 1e-12))
    above = min(c for c in cands if c >= v * (1 - 1e-12))
    near = min((below, above), key=lambda c: abs(math.log(c / v)))
    return {"richiesto": v, "piu_vicino": near, "sotto": below, "sopra": above,
            "errore_percento": round((near - v) / v * 100, 3)}


# ----------------------------------------------------------------------------- risolutore di circuiti
def parse_netlist(text: str) -> list[dict]:
    comps = []
    for raw in text.strip().splitlines():
        line = raw.split(";")[0].split("*")[0].strip() if not raw.strip().startswith("*") else ""
        if not line:
            continue
        tok = line.split()
        name = tok[0]
        kind = name[0].upper()
        if kind in "RCL":
            if len(tok) < 4:
                raise ValueError(f"riga «{line}»: servono nome, due nodi e valore")
            comps.append({"kind": kind, "name": name, "n": [tok[1], tok[2]], "value": value(tok[3])})
        elif kind in "VI":
            if len(tok) < 3:
                raise ValueError(f"riga «{line}»: servono nome e due nodi")
            rest = [x.upper() for x in tok[3:]]
            dc, ac = 0.0, 0.0
            if rest and rest[0] not in ("DC", "AC"):
                dc = value(tok[3])
            for k in ("DC", "AC"):
                if k in rest:
                    i = rest.index(k)
                    v = value(tok[3 + i + 1])
                    dc, ac = (v, ac) if k == "DC" else (dc, v)
            comps.append({"kind": kind, "name": name, "n": [tok[1], tok[2]], "dc": dc, "ac": ac})
        elif kind == "E":
            if len(tok) < 6:
                raise ValueError(f"riga «{line}»: E nome out+ out- in+ in- guadagno")
            comps.append({"kind": "E", "name": name, "n": tok[1:5], "value": value(tok[5])})
        else:
            raise ValueError(f"componente '{name}' non supportato (R, C, L, V, I, E)")
    if not comps:
        raise ValueError("netlist vuota")
    return comps


def _ground(n: str) -> bool:
    return n.lower() in ("0", "gnd", "massa")


def solve_circuit(comps: list[dict], freq: float | None = None) -> dict:
    """Analisi nodale modificata. freq=None: continua (C aperti, L in corto). Ritorna tensioni e correnti."""
    nodes = sorted({n for c in comps for n in c["n"] if not _ground(n)})
    idx = {n: i for i, n in enumerate(nodes)}
    extra = [c for c in comps if c["kind"] in "VE" or (c["kind"] == "L" and freq is None)]
    N, M = len(nodes), len(extra)
    A = np.zeros((N + M, N + M), complex)
    b = np.zeros(N + M, complex)
    w = 2 * math.pi * freq if freq else 0.0

    def stamp_y(n1, n2, y):
        for a, s in ((n1, 1), (n2, -1)):
            if _ground(a):
                continue
            for c_, t in ((n1, 1), (n2, -1)):
                if not _ground(c_):
                    A[idx[a], idx[c_]] += s * t * y
    k = N
    for c in comps:
        n1, n2 = c["n"][0], c["n"][1]
        if c["kind"] == "R":
            stamp_y(n1, n2, 1 / c["value"])
        elif c["kind"] == "C":
            if freq:
                stamp_y(n1, n2, 1j * w * c["value"])
        elif c["kind"] == "L":
            if freq:
                stamp_y(n1, n2, 1 / (1j * w * c["value"]))
        elif c["kind"] == "I":
            val = c["ac"] if freq else c["dc"]
            if not _ground(n1):
                b[idx[n1]] -= val
            if not _ground(n2):
                b[idx[n2]] += val
        if c in extra:
            if not _ground(n1):
                A[idx[n1], k] += 1
                A[k, idx[n1]] += 1
            if not _ground(n2):
                A[idx[n2], k] -= 1
                A[k, idx[n2]] -= 1
            if c["kind"] == "V":
                b[k] = c["ac"] if freq else c["dc"]
            elif c["kind"] == "E":
                p, q = c["n"][2], c["n"][3]
                if not _ground(p):
                    A[k, idx[p]] -= c["value"]
                if not _ground(q):
                    A[k, idx[q]] += c["value"]
            k += 1
    try:
        x = np.linalg.solve(A, b)
    except np.linalg.LinAlgError:
        raise ValueError("circuito non risolvibile: nodo flottante, maglia di soli generatori di tensione o "
                         "induttori in parallelo a un generatore in continua") from None
    V = {n: x[idx[n]] for n in nodes}
    I = {c["name"]: x[N + i] for i, c in enumerate(extra)}
    return {"V": V, "I": I}


def dc_report(text: str) -> dict:
    comps = parse_netlist(text)
    r = solve_circuit(comps)
    V = {n: float(v.real) for n, v in r["V"].items()}

    def v(n):
        return 0.0 if _ground(n) else V[n]
    out = {"tensioni_nodi_V": {n: round(x, 6) for n, x in V.items()}, "componenti": {}}
    for c in comps:
        if c["kind"] == "R":
            dv = v(c["n"][0]) - v(c["n"][1])
            i = dv / c["value"]
            out["componenti"][c["name"]] = {"V": round(dv, 6), "I_A": round(i, 9), "P_W": round(dv * i, 9)}
        elif c["kind"] == "L":
            # in continua l'induttore è un corto: la sua corrente va dal primo al secondo nodo
            i = float(r["I"][c["name"]].real) if c["name"] in r["I"] else 0.0
            out["componenti"][c["name"]] = {"V": 0.0, "I_A": round(i, 9)}
        elif c["kind"] in "VE":
            # la variabile MNA è la corrente che entra nel generatore dal +: quella erogata è l'opposta
            i = float(r["I"][c["name"]].real) if c["name"] in r["I"] else 0.0
            dv = v(c["n"][0]) - v(c["n"][1])
            out["componenti"][c["name"]] = {"V": round(dv, 6), "I_erogata_A": round(-i, 9),
                                            "P_erogata_W": round(-dv * i, 9)}
    return out


def ac_report(text: str, out_node: str, f_start: float, f_stop: float, points: int = 60,
              in_node: str | None = None) -> dict:
    comps = parse_netlist(text)
    if not any(c["kind"] in "VI" and c["ac"] for c in comps):
        raise ValueError("serve un generatore con 'AC 1' per l'analisi in frequenza")
    freqs = np.geomspace(f_start, f_stop, max(5, min(points, 400)))
    rows, mags = [], []
    for f in freqs:
        r = solve_circuit(comps, float(f))
        vo = 0 if _ground(out_node) else r["V"][out_node]
        vi = 1.0 if not in_node else (0 if _ground(in_node) else r["V"][in_node])
        h = vo / vi if vi != 0 else vo
        mag = 20 * math.log10(max(abs(h), 1e-30))
        mags.append(mag)
        rows.append({"f_Hz": float(f), "guadagno_dB": round(mag, 3), "fase_gradi": round(math.degrees(np.angle(h)), 2)})
    ref = max(mags)
    f3 = None
    for k in range(1, len(freqs)):
        a, b_ = mags[k - 1] - ref, mags[k] - ref
        if (a > -3 >= b_) or (a < -3 <= b_):
            t = (-3 - a) / (b_ - a)
            f3 = float(10 ** (math.log10(freqs[k - 1]) + t * (math.log10(freqs[k]) - math.log10(freqs[k - 1]))))
            break
    step = max(1, len(rows) // 25)
    return {"punti": rows[::step], "guadagno_max_dB": round(ref, 3), "f_meno3dB_Hz": f3,
            "nodo_uscita": out_node, "riferimento": in_node or "generatore AC = 1"}


# ----------------------------------------------------------------------------- formule
def led_resistor(v_supply: float, v_led: float, i_led_mA: float, series: str = "E24") -> dict:
    if v_supply <= v_led:
        raise ValueError("la tensione di alimentazione deve superare quella del LED")
    r = (v_supply - v_led) / (i_led_mA / 1000)
    e = nearest_e(r, series)
    r_std = e["sopra"]
    i = (v_supply - v_led) / r_std
    return {"R_calcolata_ohm": round(r, 2), "R_standard_ohm": r_std, "I_reale_mA": round(i * 1000, 3),
            "P_resistenza_W": round(i ** 2 * r_std, 5), "P_consigliata_W": 0.25 if i ** 2 * r_std < 0.125 else 0.5}


def divider(v_in: float, v_out: float, r_total: float = 10_000, series: str = "E24") -> dict:
    if not 0 < v_out < v_in:
        raise ValueError("serve 0 < v_out < v_in")
    best = None
    s = E_SERIES[series]
    for e1 in range(0, 7):
        for x1 in s:
            r1 = x1 * 10 ** e1
            r2_ideal = r1 * v_out / (v_in - v_out)
            r2 = nearest_e(r2_ideal, series)["piu_vicino"]
            vo = v_in * r2 / (r1 + r2)
            score = (abs(vo - v_out) / v_out, abs(math.log((r1 + r2) / r_total)))
            if best is None or score < best[0]:
                best = (score, r1, r2, vo)
    _, r1, r2, vo = best
    return {"R1_alto_ohm": r1, "R2_basso_ohm": r2, "V_out_reale": round(vo, 5),
            "errore_percento": round((vo - v_out) / v_out * 100, 3), "I_partitore_mA": round(v_in / (r1 + r2) * 1000, 4)}


def cable_drop(length_m: float, current_A: float, section_mm2: float, material: str = "rame",
               system: str = "monofase", voltage: float = 230, cos_phi: float = 1.0) -> dict:
    rho = RESISTIVITY.get(material.lower())
    if rho is None:
        raise ValueError("materiale: rame o alluminio")
    k = 2 if system in ("monofase", "continua", "dc") else math.sqrt(3)
    dv = k * rho * length_m * current_A * cos_phi / section_mm2
    return {"caduta_V": round(dv, 4), "caduta_percento": round(dv / voltage * 100, 3),
            "potenza_persa_W": round((2 if k == 2 else 3) * rho * length_m / section_mm2 * current_A ** 2, 3),
            "nota": "solo componente resistiva a 20 °C; per la scelta del cavo valgono anche portata e protezioni "
                    "(CEI 64-8)"}


def cable_section(length_m: float, current_A: float, max_drop_percent: float = 4, material: str = "rame",
                  system: str = "monofase", voltage: float = 230, cos_phi: float = 1.0) -> dict:
    sections = [0.5, 0.75, 1, 1.5, 2.5, 4, 6, 10, 16, 25, 35, 50, 70, 95, 120, 150, 185, 240]
    for s in sections:
        d = cable_drop(length_m, current_A, s, material, system, voltage, cos_phi)
        if d["caduta_percento"] <= max_drop_percent:
            return {"sezione_minima_mm2": s, **d}
    raise ValueError("serve una sezione oltre 240 mm²: rivedi tensione o percorso")


def battery_life(capacity_mAh: float, avg_current_mA: float, efficiency: float = 0.85,
                 usable_fraction: float = 0.9) -> dict:
    h = capacity_mAh * usable_fraction * efficiency / avg_current_mA
    return {"ore": round(h, 3), "giorni": round(h / 24, 3)}


def duty_average(currents_mA: list[float], durations_s: list[float]) -> dict:
    if len(currents_mA) != len(durations_s) or not currents_mA:
        raise ValueError("servono correnti e durate della stessa lunghezza")
    T = sum(durations_s)
    return {"corrente_media_mA": round(sum(i * t for i, t in zip(currents_mA, durations_s)) / T, 6),
            "periodo_s": T}


def linear_regulator(v_in: float, v_out: float, i_out_A: float, rth_ja: float | None = None,
                     t_amb: float = 25) -> dict:
    p = (v_in - v_out) * i_out_A
    out = {"potenza_dissipata_W": round(p, 4), "efficienza_percento": round(v_out / v_in * 100, 2)}
    if rth_ja:
        out["T_giunzione_C"] = round(t_amb + p * rth_ja, 2)
    return out


def buck(v_in: float, v_out: float, i_out_A: float, f_sw_Hz: float, ripple_fraction: float = 0.3) -> dict:
    if not 0 < v_out < v_in:
        raise ValueError("buck: serve 0 < v_out < v_in")
    D = v_out / v_in
    di = ripple_fraction * i_out_A
    L = (v_in - v_out) * D / (f_sw_Hz * di)
    return {"duty": round(D, 5), "L_minima_H": L, "ripple_corrente_A": round(di, 5),
            "I_picco_A": round(i_out_A + di / 2, 5)}


def rc_cutoff(r_ohm: float, c_F: float) -> dict:
    return {"f_taglio_Hz": 1 / (2 * math.pi * r_ohm * c_F), "tau_s": r_ohm * c_F}


def lc_resonance(l_H: float, c_F: float) -> dict:
    return {"f_risonanza_Hz": 1 / (2 * math.pi * math.sqrt(l_H * c_F)), "Z0_ohm": math.sqrt(l_H / c_F)}


def power_ac(voltage: float, current_A: float, cos_phi: float = 1.0, system: str = "monofase") -> dict:
    k = 1 if system == "monofase" else math.sqrt(3)
    S = k * voltage * current_A
    P = S * cos_phi
    Q = S * math.sqrt(max(0.0, 1 - cos_phi ** 2))
    return {"P_W": round(P, 4), "Q_var": round(Q, 4), "S_VA": round(S, 4)}


def mosfet_conduction(i_A: float, rds_on_ohm: float, duty: float = 1.0, rth_ja: float | None = None,
                      t_amb: float = 25) -> dict:
    p = i_A ** 2 * rds_on_ohm * duty
    out = {"potenza_W": round(p, 5)}
    if rth_ja:
        out["T_giunzione_C"] = round(t_amb + p * rth_ja, 2)
    return out


FORMULAS = {
    "led_resistor": (led_resistor, "v_supply, v_led, i_led_mA, series='E24'"),
    "divider": (divider, "v_in, v_out, r_total=10000, series='E24'"),
    "cable_drop": (cable_drop, "length_m, current_A, section_mm2, material='rame', system='monofase'|'trifase'|"
                               "'continua', voltage=230, cos_phi=1"),
    "cable_section": (cable_section, "length_m, current_A, max_drop_percent=4, material, system, voltage, cos_phi"),
    "battery_life": (battery_life, "capacity_mAh, avg_current_mA, efficiency=0.85, usable_fraction=0.9"),
    "duty_average": (duty_average, "currents_mA=[…], durations_s=[…]"),
    "linear_regulator": (linear_regulator, "v_in, v_out, i_out_A, rth_ja=None, t_amb=25"),
    "buck": (buck, "v_in, v_out, i_out_A, f_sw_Hz, ripple_fraction=0.3"),
    "rc_cutoff": (rc_cutoff, "r_ohm, c_F"),
    "lc_resonance": (lc_resonance, "l_H, c_F"),
    "power_ac": (power_ac, "voltage, current_A, cos_phi=1, system='monofase'|'trifase'"),
    "mosfet_conduction": (mosfet_conduction, "i_A, rds_on_ohm, duty=1, rth_ja=None, t_amb=25"),
    "nearest_e": (nearest_e, "v, series='E24'|'E12'|'E6'|'E96'"),
}
