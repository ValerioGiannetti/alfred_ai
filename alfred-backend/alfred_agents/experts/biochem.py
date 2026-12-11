"""Calcoli verificati per l'ingegnere biochimico: soluzioni e diluizioni, masse molari, tamponi, Beer-Lambert,
cinetica enzimatica (con stima di Km e Vmax dai dati), sequenze di DNA e proteine (Biopython)."""
from __future__ import annotations

import math
import re

# masse atomiche standard (IUPAC, g/mol) degli elementi di uso comune in biochimica
ATOMIC = {"H": 1.008, "He": 4.0026, "Li": 6.94, "B": 10.81, "C": 12.011, "N": 14.007, "O": 15.999, "F": 18.998,
          "Na": 22.990, "Mg": 24.305, "Al": 26.982, "Si": 28.085, "P": 30.974, "S": 32.06, "Cl": 35.45,
          "K": 39.098, "Ca": 40.078, "Mn": 54.938, "Fe": 55.845, "Co": 58.933, "Ni": 58.693, "Cu": 63.546,
          "Zn": 65.38, "Se": 78.971, "Br": 79.904, "Mo": 95.95, "I": 126.90, "Ba": 137.33}
# pKa a 25 °C dei tamponi più usati (per i poliprotici: la coppia più vicina al pH di lavoro)
PKA = {"acetato": 4.76, "citrato": [3.13, 4.76, 6.40], "fosfato": [2.15, 7.20, 12.35], "tris": 8.07,
       "hepes": 7.48, "mes": 6.15, "mops": 7.20, "pipes": 6.76, "bicarbonato": [6.35, 10.33], "glicina": [2.34, 9.60],
       "tricina": 8.05, "bicina": 8.26, "borato": 9.24, "imidazolo": 6.95, "carbonato": [6.35, 10.33]}
DTRIS = -0.028          # variazione del pKa del Tris per °C


def molar_mass(formula: str) -> dict:
    """Massa molare da una formula con parentesi e idrati: 'C6H12O6', 'Ca(OH)2', 'CuSO4·5H2O'."""
    def parse(f: str) -> dict:
        tokens = re.findall(r"[A-Z][a-z]?|\d+|\(|\)", f)
        stack = [{}]
        i = 0
        while i < len(tokens):
            t = tokens[i]
            if t == "(":
                stack.append({})
            elif t == ")":
                grp = stack.pop()
                n = int(tokens[i + 1]) if i + 1 < len(tokens) and tokens[i + 1].isdigit() else 1
                if n > 1 or (i + 1 < len(tokens) and tokens[i + 1].isdigit()):
                    i += 1
                for el, c in grp.items():
                    stack[-1][el] = stack[-1].get(el, 0) + c * n
            elif t.isdigit():
                raise ValueError(f"numero fuori posto in {f}")
            else:
                if t not in ATOMIC:
                    raise ValueError(f"elemento sconosciuto: {t}")
                n = int(tokens[i + 1]) if i + 1 < len(tokens) and tokens[i + 1].isdigit() else 1
                if i + 1 < len(tokens) and tokens[i + 1].isdigit():
                    i += 1
                stack[-1][t] = stack[-1].get(t, 0) + n
            i += 1
        if len(stack) != 1:
            raise ValueError("parentesi non bilanciate")
        return stack[0]
    total: dict = {}
    for part in re.split(r"[·.*]", formula.replace(" ", "")):
        m = re.match(r"^(\d+)(.*)$", part)
        k, body = (int(m.group(1)), m.group(2)) if m else (1, part)
        for el, c in parse(body).items():
            total[el] = total.get(el, 0) + c * k
    mm = sum(ATOMIC[el] * c for el, c in total.items())
    return {"formula": formula, "atomi": total, "massa_molare_g_mol": round(mm, 4)}


def solution_mass(molarity_M: float, volume_mL: float, molar_mass_g_mol: float | None = None,
                  formula: str | None = None, purity: float = 1.0) -> dict:
    mw = molar_mass_g_mol or (molar_mass(formula)["massa_molare_g_mol"] if formula else None)
    if not mw:
        raise ValueError("serve la massa molare o la formula")
    g = molarity_M * volume_mL / 1000 * mw / purity
    return {"grammi": g, "milligrammi": g * 1000, "massa_molare_g_mol": mw}


def dilution(c1: float, v1: float | None = None, c2: float | None = None, v2: float | None = None) -> dict:
    """C1·V1 = C2·V2: lascia vuota l'incognita (stesse unità per le due concentrazioni e i due volumi)."""
    known = {"c1": c1, "v1": v1, "c2": c2, "v2": v2}
    missing = [k for k, v in known.items() if v is None]
    if len(missing) != 1:
        raise ValueError("lascia vuota esattamente una grandezza tra v1, c2, v2")
    k = missing[0]
    if k == "v1":
        v1 = c2 * v2 / c1
    elif k == "c2":
        c2 = c1 * v1 / v2
    else:
        v2 = c1 * v1 / c2
    out = {"c1": c1, "v1": v1, "c2": c2, "v2": v2}
    out["solvente_da_aggiungere"] = v2 - v1
    return out


def _pka(buffer: str, ph: float | None, temp_C: float) -> float:
    b = buffer.lower()
    if b not in PKA:
        raise ValueError(f"tampone sconosciuto: {buffer} (noti: {', '.join(PKA)})")
    v = PKA[b]
    if isinstance(v, list):
        v = min(v, key=lambda p: abs(p - (ph if ph is not None else 7.0)))
    if b == "tris":
        v += DTRIS * (temp_C - 25)
    return v


def buffer_ph(buffer: str, base_M: float, acid_M: float, temp_C: float = 25.0) -> dict:
    pka = _pka(buffer, None, temp_C)
    ph = pka + math.log10(base_M / acid_M)
    return {"pH": round(ph, 3), "pKa": round(pka, 3), "rapporto_base_acido": base_M / acid_M,
            "nota": "Henderson-Hasselbalch: valida tra pKa−1 e pKa+1 e a forza ionica bassa"}


def buffer_recipe(buffer: str, ph: float, total_M: float, volume_mL: float, temp_C: float = 25.0) -> dict:
    pka = _pka(buffer, ph, temp_C)
    r = 10 ** (ph - pka)
    base = total_M * r / (1 + r)
    acid = total_M - base
    out = {"pKa": round(pka, 3), "base_M": base, "acido_M": acid, "rapporto_base_acido": r,
           "base_mmol": base * volume_mL, "acido_mmol": acid * volume_mL}
    if abs(ph - pka) > 1:
        out["avviso"] = "pH oltre pKa±1: potere tampone scarso, scegli un altro tampone"
    return out


def beer_lambert(absorbance: float | None = None, epsilon_M_cm: float | None = None, path_cm: float = 1.0,
                 conc_M: float | None = None) -> dict:
    if absorbance is None:
        return {"assorbanza": epsilon_M_cm * path_cm * conc_M}
    if conc_M is None:
        return {"concentrazione_M": absorbance / (epsilon_M_cm * path_cm)}
    return {"epsilon_M_cm": absorbance / (path_cm * conc_M)}


def michaelis_menten(S: float, Km: float, Vmax: float, I: float | None = None, Ki: float | None = None,
                     inhibition: str = "competitiva") -> dict:
    if I and Ki:
        a = 1 + I / Ki
        if inhibition == "competitiva":
            v = Vmax * S / (a * Km + S)
        elif inhibition == "non_competitiva":
            v = Vmax / a * S / (Km + S)
        else:   # incompetitiva
            v = Vmax / a * S / (Km / a + S)
    else:
        v = Vmax * S / (Km + S)
    return {"v": v, "frazione_di_Vmax": v / Vmax}


def fit_michaelis_menten(S: list[float], v: list[float]) -> dict:
    """Km e Vmax ai minimi quadrati non lineari (più affidabile di Lineweaver-Burk), con errore standard."""
    import numpy as np
    from scipy.optimize import curve_fit
    S_, v_ = np.asarray(S, float), np.asarray(v, float)
    if len(S_) < 3 or len(S_) != len(v_):
        raise ValueError("servono almeno 3 coppie (S, v)")
    p0 = [float(np.median(S_)), float(v_.max())]
    (Km, Vmax), cov = curve_fit(lambda s, km, vm: vm * s / (km + s), S_, v_, p0=p0, maxfev=20000)
    err = np.sqrt(np.diag(cov))
    pred = Vmax * S_ / (Km + S_)
    r2 = 1 - ((v_ - pred) ** 2).sum() / max(((v_ - v_.mean()) ** 2).sum(), 1e-30)
    # Lineweaver-Burk per confronto
    k, q = np.polyfit(1 / S_, 1 / v_, 1)
    return {"Km": float(Km), "Vmax": float(Vmax), "errore_Km": float(err[0]), "errore_Vmax": float(err[1]),
            "R2": float(r2), "Lineweaver_Burk": {"Km": float(k / q), "Vmax": float(1 / q)}}


def q10(rate1: float, T1_C: float, T2_C: float, q10_value: float = 2.0) -> dict:
    return {"velocita_T2": rate1 * q10_value ** ((T2_C - T1_C) / 10)}


def doubling_time(N0: float, N: float, hours: float) -> dict:
    g = hours * math.log(2) / math.log(N / N0)
    return {"tempo_duplicazione_h": g, "velocita_crescita_per_h": math.log(2) / g}


def rcf_rpm(radius_cm: float, rpm: float | None = None, rcf_g: float | None = None) -> dict:
    if rpm is not None:
        return {"rcf_g": 1.118e-5 * radius_cm * rpm ** 2}
    return {"rpm": math.sqrt(rcf_g / (1.118e-5 * radius_cm))}


def dna_conc(ng_per_uL: float, length_bp: int, kind: str = "ds") -> dict:
    """Da ng/µL a nM (DNA a doppio filamento: 650 g/mol per bp; singolo: 330 g/mol per base)."""
    per = 650 if kind == "ds" else 330
    nM = ng_per_uL * 1e6 / (length_bp * per)
    return {"nM": nM, "pmol_per_uL": nM / 1000}


def ligation(vector_ng: float, vector_bp: int, insert_bp: int, ratio: float = 3.0) -> dict:
    """Quantità di inserto per un rapporto molare inserto:vettore."""
    return {"inserto_ng": vector_ng * insert_bp / vector_bp * ratio}


# ----------------------------------------------------------------------------- sequenze (Biopython)
def _clean(seq: str) -> str:
    return re.sub(r"[\s\d]", "", seq).upper()


def dna_tools(seq: str, op: str = "analizza", Na_mM: float = 50, Mg_mM: float = 0, dNTPs_mM: float = 0,
              primer_nM: float = 250, enzymes: list[str] | None = None) -> dict:
    from Bio.Seq import Seq
    from Bio.SeqUtils import MeltingTemp as mt, gc_fraction
    s = _clean(seq)
    if not s or not re.fullmatch(r"[ACGTUNRYSWKMBDHV]+", s):
        raise ValueError("sequenza di DNA/RNA non valida (lettere A C G T/U e codici IUPAC)")
    sq = Seq(s)
    out: dict = {"lunghezza": len(s)}
    if op in ("analizza", "primer"):
        out["GC_percento"] = round(gc_fraction(sq) * 100, 2)
        if len(s) <= 60 and "N" not in s:
            out["Tm_NN_C"] = round(mt.Tm_NN(sq, Na=Na_mM, Mg=Mg_mM, dNTPs=dNTPs_mM, dnac1=primer_nM, dnac2=0), 2)
        out["Tm_Wallace_C"] = round(mt.Tm_Wallace(sq), 1) if len(s) <= 30 else None
        out["complementare_inversa"] = str(sq.reverse_complement())
    if op == "primer":
        rc = str(sq.reverse_complement())
        hairpin = max((k for k in range(4, len(s) // 2) for i in range(len(s) - 2 * k)
                       if s[i:i + k] in rc[: len(s) - i - k]), default=0)
        three = s[-5:]
        out["clamp_GC_3p"] = sum(c in "GC" for c in three)
        out["autocomplementarita_max_bp"] = hairpin
        out["ripetizioni"] = bool(re.search(r"(A{5,}|C{5,}|G{5,}|T{5,}|(..)\2{3,})", s))
        out["consigli"] = ("Primer: 18-25 nt, GC 40-60%, Tm 55-65 °C (coppia entro 2-3 °C), 1-3 G/C nelle "
                           "ultime 5 basi, niente forcine ≥ 4 bp né ripetizioni.")
    if op == "traduci":
        out["proteina"] = str(sq.translate(to_stop=False))
    if op == "orf":
        orfs = []
        for strand, x in ((+1, sq), (-1, sq.reverse_complement())):
            for frame in range(3):
                prot = str(x[frame:len(x) - (len(x) - frame) % 3].translate())
                pos = 0
                for chunk in prot.split("*"):
                    i = chunk.find("M")
                    if i >= 0 and len(chunk) - i >= 30:
                        orfs.append({"filamento": strand, "frame": frame + 1, "inizio_aa": pos + i,
                                     "lunghezza_aa": len(chunk) - i})
                    pos += len(chunk) + 1
        out["orf_almeno_30_aa"] = sorted(orfs, key=lambda o: -o["lunghezza_aa"])[:10]
    if op == "restrizione":
        from Bio.Restriction import CommOnly, RestrictionBatch
        batch = RestrictionBatch(enzymes) if enzymes else CommOnly
        hits = batch.search(sq)
        out["siti"] = {str(e): pos for e, pos in sorted(hits.items(), key=lambda kv: str(kv[0])) if pos}
        out["tagliano_una_volta"] = sorted(str(e) for e, pos in hits.items() if len(pos) == 1)
    return out


def protein_tools(seq: str) -> dict:
    from Bio.SeqUtils.ProtParam import ProteinAnalysis
    s = _clean(seq).replace("*", "")
    if not s or not re.fullmatch(r"[ACDEFGHIKLMNPQRSTVWY]+", s):
        raise ValueError("sequenza proteica non valida (20 amminoacidi standard)")
    p = ProteinAnalysis(s)
    ext_red, ext_ox = p.molar_extinction_coefficient()
    return {"lunghezza_aa": len(s), "massa_Da": round(p.molecular_weight(), 2),
            "punto_isoelettrico": round(p.isoelectric_point(), 3), "GRAVY": round(p.gravy(), 3),
            "indice_instabilita": round(p.instability_index(), 2),
            "epsilon_280_M_cm": {"cisteine_ridotte": ext_red, "ponti_disolfuro": ext_ox},
            "A280_1mg_per_mL": round(ext_red / p.molecular_weight(), 4)}


FORMULAS = {
    "molar_mass": (molar_mass, "formula"),
    "solution_mass": (solution_mass, "molarity_M, volume_mL, molar_mass_g_mol=None, formula=None, purity=1"),
    "dilution": (dilution, "c1, v1, c2, v2 (lascia None l'incognita)"),
    "buffer_ph": (buffer_ph, "buffer, base_M, acid_M, temp_C=25"),
    "buffer_recipe": (buffer_recipe, "buffer, ph, total_M, volume_mL, temp_C=25"),
    "beer_lambert": (beer_lambert, "absorbance | epsilon_M_cm | conc_M (una incognita), path_cm=1"),
    "michaelis_menten": (michaelis_menten, "S, Km, Vmax, I=None, Ki=None, inhibition='competitiva'|"
                                           "'non_competitiva'|'incompetitiva'"),
    "fit_michaelis_menten": (fit_michaelis_menten, "S=[…], v=[…]"),
    "q10": (q10, "rate1, T1_C, T2_C, q10_value=2"),
    "doubling_time": (doubling_time, "N0, N, hours"),
    "rcf_rpm": (rcf_rpm, "radius_cm, rpm=None | rcf_g=None"),
    "dna_conc": (dna_conc, "ng_per_uL, length_bp, kind='ds'|'ss'"),
    "ligation": (ligation, "vector_ng, vector_bp, insert_bp, ratio=3"),
}
