"""Problemi di biochimica con risposta verificabile (stesso formato di problems.py). La verità la calcola
biochem.py; le frasi riservate restano al banco di prova."""
from __future__ import annotations

import math

from . import biochem
from .problems import _pick, fmt, generate as _generate

COMPOUNDS = {"NaCl": "cloruro di sodio", "KCl": "cloruro di potassio", "C6H12O6": "glucosio",
             "C4H11NO3": "Tris base", "MgCl2·6H2O": "cloruro di magnesio esaidrato", "CaCl2·2H2O":
             "cloruro di calcio diidrato", "C10H16N2O8": "EDTA (acido)", "NaH2PO4·H2O": "fosfato monosodico "
             "monoidrato", "C12H22O11": "saccarosio", "CH4N2O": "urea"}


def weigh(rng, lang, heldout):
    f = rng.choice(list(COMPOUNDS))
    M = rng.choice([0.005, 0.01, 0.05, 0.1, 0.15, 0.25, 0.5, 1.0])
    V = rng.choice([50, 100, 250, 500, 1000])
    r = biochem.solution_mass(M, V, formula=f)
    mM = M * 1000
    T = {"it": [f"Quanti grammi di {COMPOUNDS[f]} ({f}) servono per preparare {V} mL di soluzione {fmt(mM, lang)} mM?",
                f"Devo fare {V} mL di {f} a {fmt(mM, lang)} mM: quanto pesare, in grammi?",
                f"Massa (g) di {f} da sciogliere per ottenere {V} mL a concentrazione {fmt(mM, lang)} mM."],
         "en": [f"How many grams of {f} are needed to make {V} mL of a {fmt(mM, lang)} mM solution?",
                f"Mass (g) of {f} to dissolve for {V} mL at {fmt(mM, lang)} mM."]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"Massa molare di {f}: {fmt(r['massa_molare_g_mol'], 'it', 5)} g/mol.",
             f"m = C·V·MM = {fmt(M, 'it')} mol/L · {fmt(V / 1000, 'it')} L · {fmt(r['massa_molare_g_mol'], 'it', 5)} "
             f"g/mol = {fmt(r['grammi'], 'it')} g."]
    tools = [("bio_formula", {"name": "solution_mass", "params": {"molarity_M": M, "volume_mL": V, "formula": f}})]
    return tpl, r["grammi"], "g", "g", steps, tools, ho


def dilute(rng, lang, heldout):
    c1 = rng.choice([10, 20, 50, 100, 1000])
    c2 = rng.choice([1, 2, 5, 0.5])
    v2 = rng.choice([10, 25, 50, 100, 500])
    v1 = c2 * v2 / c1
    T = {"it": [f"Da una soluzione stock {c1} mM voglio {v2} mL a {fmt(c2, lang)} mM. Quanti µL di stock prelevo?",
                f"Quanto stock {c1} mM (in µL) serve per {v2} mL di soluzione {fmt(c2, lang)} mM?",
                f"Diluizione: stock {c1} mM, obiettivo {fmt(c2, lang)} mM in {v2} mL. Volume di stock in µL?"],
         "en": [f"From a {c1} mM stock I need {v2} mL at {fmt(c2, lang)} mM. How many µL of stock?",
                f"Dilution: {c1} mM stock, target {fmt(c2, lang)} mM in {v2} mL. Stock volume in µL?"]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"C1·V1 = C2·V2 → V1 = {fmt(c2, 'it')}·{v2}/{c1} = {fmt(v1, 'it')} mL = {fmt(v1 * 1000, 'it')} µL; "
             f"si porta a {v2} mL con il solvente."]
    tools = [("bio_formula", {"name": "dilution", "params": {"c1": c1, "v1": None, "c2": c2, "v2": v2}})]
    return tpl, v1 * 1000, "uL", "µL", steps, tools, ho


def buffer(rng, lang, heldout):
    b = rng.choice(["acetato", "fosfato", "hepes", "mops", "mes", "tris"])
    base = rng.choice([10, 20, 30, 40, 60, 80])
    acid = rng.choice([10, 20, 30, 40, 60, 80])
    r = biochem.buffer_ph(b, base, acid)
    T = {"it": [f"Un tampone {b} contiene {base} mM della forma basica e {acid} mM della forma acida (25 °C). Qual è "
                f"il pH (Henderson-Hasselbalch)?",
                f"pH di un tampone {b} con base coniugata {base} mM e acido {acid} mM, a 25 °C?",
                f"Calcola il pH a 25 °C di una miscela {b}: {base} mM di base e {acid} mM di acido."],
         "en": [f"A {b} buffer has {base} mM of the base form and {acid} mM of the acid form (25 °C). What is the pH "
                f"(Henderson–Hasselbalch)?",
                f"pH at 25 °C of a {b} buffer with {base} mM base and {acid} mM acid?"]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"pKa del {b} (coppia utile) = {fmt(r['pKa'], 'it', 4)}.",
             f"pH = pKa + log([base]/[acido]) = {fmt(r['pKa'], 'it', 4)} + log({base}/{acid}) = {fmt(r['pH'], 'it', 4)}."]
    tools = [("bio_formula", {"name": "buffer_ph", "params": {"buffer": b, "base_M": base / 1000,
                                                              "acid_M": acid / 1000}})]
    return tpl, r["pH"], "", "", steps, tools, ho


def beer(rng, lang, heldout):
    A = rng.choice([0.12, 0.25, 0.4, 0.55, 0.8, 1.1])
    eps = rng.choice([6220, 15000, 22000, 43824, 55000])
    l = rng.choice([1, 1, 0.5])
    c = A / (eps * l) * 1e6
    T = {"it": [f"Una soluzione ha assorbanza {fmt(A, lang)} in una cuvetta da {fmt(l, lang)} cm; il coefficiente di "
                f"estinzione molare è {eps} M⁻¹cm⁻¹. Che concentrazione ha, in µM?",
                f"Con A = {fmt(A, lang)}, ε = {eps} M⁻¹·cm⁻¹ e cammino ottico {fmt(l, lang)} cm, quanto vale la "
                f"concentrazione (µM)?",
                f"Concentrazione in µM dalla legge di Beer-Lambert: assorbanza {fmt(A, lang)}, ε {eps} M⁻¹cm⁻¹, "
                f"cuvetta {fmt(l, lang)} cm."],
         "en": [f"A solution reads absorbance {fmt(A, lang)} in a {fmt(l, lang)} cm cuvette; the molar extinction "
                f"coefficient is {eps} M⁻¹cm⁻¹. What is the concentration in µM?",
                f"Beer–Lambert: A = {fmt(A, lang)}, ε = {eps} M⁻¹cm⁻¹, path {fmt(l, lang)} cm. Concentration in µM?"]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"c = A/(ε·l) = {fmt(A, 'it')}/({eps}·{fmt(l, 'it')}) = {fmt(c / 1e6, 'it')} M = {fmt(c, 'it')} µM."]
    tools = [("bio_formula", {"name": "beer_lambert", "params": {"absorbance": A, "epsilon_M_cm": eps,
                                                                 "path_cm": l}})]
    return tpl, c, "uM", "µM", steps, tools, ho


def mm_rate(rng, lang, heldout):
    Km = rng.choice([0.5, 1, 2, 5, 10, 25])
    Vmax = rng.choice([20, 50, 100, 150, 300])
    S = rng.choice([0.5, 1, 2, 5, 10, 20, 50])
    v = Vmax * S / (Km + S)
    T = {"it": [f"Un enzima ha Km = {fmt(Km, lang)} mM e Vmax = {Vmax} µmol/min. Che velocità ha con substrato "
                f"{fmt(S, lang)} mM?",
                f"Velocità iniziale (µmol/min) di un enzima michaelisiano con Km {fmt(Km, lang)} mM, Vmax {Vmax} "
                f"µmol/min e [S] = {fmt(S, lang)} mM?",
                f"Con [S] = {fmt(S, lang)} mM, Km = {fmt(Km, lang)} mM e Vmax = {Vmax} µmol/min, quanto vale v?"],
         "en": [f"An enzyme has Km = {fmt(Km, lang)} mM and Vmax = {Vmax} µmol/min. What is the rate at "
                f"{fmt(S, lang)} mM substrate?",
                f"Initial rate (µmol/min) for Km {fmt(Km, lang)} mM, Vmax {Vmax} µmol/min, [S] = {fmt(S, lang)} mM?"]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"v = Vmax·[S]/(Km + [S]) = {Vmax}·{fmt(S, 'it')}/({fmt(Km, 'it')} + {fmt(S, 'it')}) = {fmt(v, 'it')} "
             f"µmol/min."]
    tools = [("bio_formula", {"name": "michaelis_menten", "params": {"S": S, "Km": Km, "Vmax": Vmax}})]
    return tpl, v, "umol/min", "µmol/min", steps, tools, ho


def molar(rng, lang, heldout):
    f = rng.choice(list(COMPOUNDS) + ["C8H10N4O2", "C3H7NO2", "C2H5OH", "C6H8O7", "KH2PO4", "Na2HPO4·7H2O"])
    r = biochem.molar_mass(f)
    T = {"it": [f"Qual è la massa molare di {f}?", f"Calcola la massa molare (g/mol) del composto {f}.",
                f"Quanti grammi pesa una mole di {f}?"],
         "en": [f"What is the molar mass of {f}?", f"Compute the molar mass (g/mol) of {f}."]}
    tpl, ho = _pick(rng, T, lang, heldout)
    atoms = ", ".join(f"{el}×{n}" for el, n in r["atomi"].items())
    steps = [f"Atomi: {atoms}.", f"Somma delle masse atomiche = {fmt(r['massa_molare_g_mol'], 'it', 5)} g/mol."]
    tools = [("bio_formula", {"name": "molar_mass", "params": {"formula": f}})]
    return tpl, r["massa_molare_g_mol"], "g/mol", "g/mol", steps, tools, ho


def dna_molar(rng, lang, heldout):
    ng = rng.choice([10, 25, 50, 80, 120, 250])
    bp = rng.choice([500, 1000, 1500, 3000, 5400, 7000])
    r = biochem.dna_conc(ng, bp)
    T = {"it": [f"Un frammento di DNA a doppio filamento di {bp} bp è a {ng} ng/µL. Che concentrazione ha in nM "
                f"(650 g/mol per bp)?",
                f"Converti {ng} ng/µL di dsDNA lungo {bp} bp in nM (usa 650 g/mol per coppia di basi).",
                f"Quanti nM sono {ng} ng/µL di un plasmide da {bp} bp (650 Da per bp)?"],
         "en": [f"A {bp} bp double-stranded DNA fragment is at {ng} ng/µL. What is its concentration in nM "
                f"(650 g/mol per bp)?",
                f"Convert {ng} ng/µL of {bp} bp dsDNA to nM (650 g/mol per bp)."]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"MM = {bp}·650 = {fmt(bp * 650, 'it')} g/mol; c = {ng} ng/µL = {ng} mg/L.",
             f"c = {ng}·10⁻³ g/L / {fmt(bp * 650, 'it')} g/mol = {fmt(r['nM'], 'it')} nM."]
    tools = [("bio_formula", {"name": "dna_conc", "params": {"ng_per_uL": ng, "length_bp": bp}})]
    return tpl, r["nM"], "nM", "nM", steps, tools, ho


def doubling(rng, lang, heldout):
    N0 = rng.choice([1e5, 5e5, 1e6, 2e6])
    k = rng.choice([2, 3, 4, 5, 6])
    hours = rng.choice([4, 6, 8, 10, 12])
    N = N0 * 2 ** k * rng.choice([1, 1.2, 0.9])
    g = biochem.doubling_time(N0, N, hours)["tempo_duplicazione_h"]
    T = {"it": [f"Una coltura passa da {fmt(N0, lang)} a {fmt(N, lang)} cellule in {hours} ore. Qual è il tempo di "
                f"duplicazione in minuti?",
                f"Tempo di raddoppio (min): {fmt(N0, lang)} cellule diventano {fmt(N, lang)} dopo {hours} h di "
                f"crescita esponenziale.",
                f"In crescita esponenziale, da {fmt(N0, lang)} a {fmt(N, lang)} cellule in {hours} h: ogni quanti "
                f"minuti raddoppiano?"],
         "en": [f"A culture grows from {fmt(N0, lang)} to {fmt(N, lang)} cells in {hours} hours. What is the "
                f"doubling time in minutes?",
                f"Doubling time (min): {fmt(N0, lang)} cells become {fmt(N, lang)} after {hours} h of exponential "
                f"growth."]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"Numero di duplicazioni = log2(N/N0) = {fmt(math.log2(N / N0), 'it')}.",
             f"g = {hours} h / {fmt(math.log2(N / N0), 'it')} = {fmt(g, 'it')} h = {fmt(g * 60, 'it')} min."]
    tools = [("bio_formula", {"name": "doubling_time", "params": {"N0": N0, "N": N, "hours": hours}})]
    return tpl, g * 60, "minute", "min", steps, tools, ho


def centrifuge(rng, lang, heldout):
    r = rng.choice([6, 7.5, 8.4, 9.5, 10, 15])
    rpm = rng.choice([3000, 5000, 8000, 12000, 13300, 15000])
    g = biochem.rcf_rpm(r, rpm=rpm)["rcf_g"]
    T = {"it": [f"Una centrifuga con raggio {fmt(r, lang)} cm gira a {rpm} rpm. Quanti g (RCF) produce?",
                f"RCF in g per {rpm} giri al minuto con un rotore da {fmt(r, lang)} cm di raggio?",
                f"A {rpm} rpm e raggio {fmt(r, lang)} cm, che forza centrifuga relativa si ottiene (g)?"],
         "en": [f"A centrifuge with a {fmt(r, lang)} cm radius spins at {rpm} rpm. What RCF (×g) does it produce?",
                f"RCF in g at {rpm} rpm with a {fmt(r, lang)} cm rotor radius?"]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"RCF = 1,118·10⁻⁵·r·rpm² = 1,118·10⁻⁵·{fmt(r, 'it')}·{rpm}² = {fmt(g, 'it')} g."]
    tools = [("bio_formula", {"name": "rcf_rpm", "params": {"radius_cm": r, "rpm": rpm}})]
    return tpl, g, "", "g", steps, tools, ho


FAMILIES = {f.__name__: f for f in (weigh, dilute, buffer, beer, mm_rate, molar, dna_molar, doubling, centrifuge)}


def generate(n: int, seed: int = 0, heldout: bool = False, **kw):
    return _generate(n, seed, heldout, catalog=FAMILIES, domain="biochimica", **kw)
