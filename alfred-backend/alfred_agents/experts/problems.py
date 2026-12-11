"""Problemi di meccanica con risposta verificabile, generati a caso: dati per l'addestramento e il banco di prova.

Ogni famiglia di problemi:
- sceglie numeri realistici (profili, materiali, carichi da officina e da edilizia leggera);
- chiede ogni volta una grandezza diversa (diretta o inversa: "quanto si inflette?" e "che carico massimo?"),
  con frasi diverse in italiano e in inglese: il modello deve imparare la fisica, non uno schema di frase
  (il limite dei premi esatti visto negli studi sulle travi);
- calcola la risposta con mech.py (la verità la dà il codice) e scrive i passaggi della soluzione;
- indica quali strumenti userebbe l'esperto, per gli esempi con chiamate ai tool.

Le frasi con indice "riservato" (l'ultima di ogni lingua) non escono mai nell'addestramento: servono al banco
di prova per vedere se il modello generalizza a domande formulate in modo nuovo.
"""
from __future__ import annotations

import hashlib
import math
import random
from dataclasses import asdict, dataclass, field

from . import mech


@dataclass
class Problem:
    id: str
    family: str
    lang: str
    question: str
    answer: float                 # nell'unità `unit`
    unit: str                     # stringa pint (es. "kN*m", "mm", "MPa", "" per numeri puri)
    unit_label: str               # come scriverla nella risposta (es. "kN·m")
    steps: list[str]
    tools: list[tuple[str, dict]] = field(default_factory=list)   # (nome tool, argomenti) nell'ordine
    rel_tol: float = 0.015
    heldout: bool = False         # frase riservata al banco di prova
    kind: str = "numero"          # numero (Risposta: valore unità) | codice (si verifica con i test)
    tests: list[str] = field(default_factory=list)                # per kind = "codice": assert da superare
    domain: str = "meccanica"

    def as_dict(self) -> dict:
        return asdict(self)


def fmt(x: float, lang: str, sig: int = 3) -> str:
    """Numero leggibile con 3 cifre significative e la virgola in italiano."""
    if x == 0:
        return "0"
    digits = max(0, sig - 1 - int(math.floor(math.log10(abs(x)))))
    s = f"{x:.{digits}f}" if digits <= 6 else f"{x:.{sig - 1}e}"
    if "." in s and "e" not in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",") if lang == "it" else s


def _pick(rng: random.Random, templates: dict[str, list[str]], lang: str, heldout: bool) -> tuple[str, bool]:
    ts = templates[lang]
    if heldout:
        return ts[-1], True
    return ts[rng.randrange(len(ts) - 1)] if len(ts) > 1 else ts[0], False


def _mat(rng, choices=("S235", "S275", "S355")):
    return mech.material(rng.choice(choices))


# ====================================================================== famiglie
def ss_point(rng, lang, heldout):
    L = rng.choice([2, 2.5, 3, 4, 5, 6])
    a = round(rng.uniform(0.2, 0.8) * L, 1)
    P = rng.choice([2, 5, 8, 10, 12, 15, 20, 25])
    r = mech.beam("appoggiata", L, [mech.Load("point", P * 1000, a)])
    ask = rng.choice(["RA", "RB", "M"])
    T = {
        "it": [f"Una trave semplicemente appoggiata lunga {fmt(L, lang)} m porta un carico concentrato di {P} kN "
               f"a {fmt(a, lang)} m dall'appoggio sinistro A. {{q}}",
               f"Trave appoggiata-appoggiata, luce {fmt(L, lang)} m, forza di {P} kN applicata a {fmt(a, lang)} m da A. "
               f"{{q}}",
               f"Su un appoggio A e un carrello B distanti {fmt(L, lang)} m poggia una trave; a {fmt(a, lang)} m da A "
               f"agisce un peso di {P} kN. {{q}}"],
        "en": [f"A simply supported beam with a span of {fmt(L, lang)} m carries a {P} kN point load "
               f"{fmt(a, lang)} m from the left support A. {{q}}",
               f"A beam is pinned at A and on a roller at B, {fmt(L, lang)} m apart. A {P} kN load acts "
               f"{fmt(a, lang)} m from A. {{q}}"],
    }
    Q = {"RA": {"it": "Quanto vale la reazione in A?", "en": "Find the reaction at A."},
         "RB": {"it": "Calcola la reazione nell'appoggio B.", "en": "What is the reaction at B?"},
         "M": {"it": "Qual è il momento flettente massimo?", "en": "Determine the maximum bending moment."}}
    tpl, ho = _pick(rng, T, lang, heldout)
    q = tpl.replace("{q}", Q[ask][lang])
    RA, RB = r.reactions["RA_N"] / 1000, r.reactions["RB_N"] / 1000
    ans, unit, lab = {"RA": (RA, "kN", "kN"), "RB": (RB, "kN", "kN"), "M": (r.M_max / 1000, "kN*m", "kN·m")}[ask]
    b = L - a
    steps = [f"Equilibrio alla rotazione attorno ad A: RB·L = P·a → RB = {P}·{fmt(a, 'it')}/{fmt(L, 'it')} = "
             f"{fmt(RB, 'it')} kN.",
             f"Equilibrio verticale: RA = P − RB = {fmt(RA, 'it')} kN.",
             f"Il momento massimo è sotto il carico: M = RA·a = {fmt(RA, 'it')}·{fmt(a, 'it')} = "
             f"{fmt(r.M_max / 1000, 'it')} kN·m (verifica: P·a·b/L con b = {fmt(b, 'it')} m)."]
    tools = [("beam_calc", {"support": "appoggiata", "L_m": L, "loads": [{"kind": "point", "value": P, "a": a}]})]
    return q, ans, unit, lab, steps, tools, ho


def ss_udl(rng, lang, heldout):
    L = rng.choice([3, 4, 4.5, 5, 6, 7])
    q_ = rng.choice([2, 3, 4, 5, 6, 8, 10, 12])
    prof = rng.choice([("IPE 160", 869.3), ("IPE 180", 1317), ("IPE 200", 1943), ("IPE 220", 2772),
                       ("IPE 240", 3892)])
    E = 210e9
    I = prof[1] * 1e-8
    r = mech.beam("appoggiata", L, [mech.Load("uniform", q_ * 1000)], E, I)
    ask = rng.choice(["M", "f", "R"])
    T = {
        "it": [f"Una trave in acciaio {prof[0]} (Ix = {fmt(prof[1], lang, 4)} cm⁴, E = 210 GPa), semplicemente "
               f"appoggiata, ha luce {fmt(L, lang)} m e porta un carico distribuito uniforme di {q_} kN/m "
               f"(peso proprio compreso). {{q}}",
               f"Solaio leggero: travetto {prof[0]} appoggiato agli estremi, luce {fmt(L, lang)} m, carico "
               f"{q_} kN/m su tutta la luce. Ix = {fmt(prof[1], lang, 4)} cm⁴, E = 210 GPa. {{q}}",
               f"Una putrella {prof[0]} lunga {fmt(L, lang)} m, appoggiata alle estremità, sostiene {q_} kN per "
               f"metro. Con Ix = {fmt(prof[1], lang, 4)} cm⁴ ed E = 210 GPa: {{q}}"],
        "en": [f"A simply supported steel {prof[0]} beam (Ix = {fmt(prof[1], lang, 4)} cm⁴, E = 210 GPa) spans "
               f"{fmt(L, lang)} m under a uniform load of {q_} kN/m. {{q}}",
               f"An {prof[0]} joist spans {fmt(L, lang)} m between two simple supports and carries {q_} kN/m. "
               f"Take Ix = {fmt(prof[1], lang, 4)} cm⁴ and E = 210 GPa. {{q}}"],
    }
    Q = {"M": {"it": "Quanto vale il momento flettente massimo?", "en": "Find the maximum bending moment."},
         "f": {"it": "Calcola la freccia massima in mezzeria.", "en": "What is the maximum midspan deflection?"},
         "R": {"it": "Quanto vale ciascuna reazione vincolare?", "en": "What is each support reaction?"}}
    tpl, ho = _pick(rng, T, lang, heldout)
    qtext = tpl.replace("{q}", Q[ask][lang])
    ans = {"M": (r.M_max / 1000, "kN*m", "kN·m"), "f": (r.deflection_max * 1000, "mm", "mm"),
           "R": (r.reactions["RA_N"] / 1000, "kN", "kN")}[ask]
    steps = [f"Reazioni: RA = RB = qL/2 = {q_}·{fmt(L, 'it')}/2 = {fmt(q_ * L / 2, 'it')} kN.",
             f"Momento massimo in mezzeria: M = qL²/8 = {q_}·{fmt(L, 'it')}²/8 = {fmt(r.M_max / 1000, 'it')} kN·m.",
             f"Freccia: f = 5qL⁴/(384 E I) = {fmt(r.deflection_max * 1000, 'it')} mm "
             f"(circa L/{L / r.deflection_max:.0f})."]
    tools = [("beam_calc", {"support": "appoggiata", "L_m": L, "loads": [{"kind": "uniform", "value": q_}],
                            "E_GPa": 210, "I_cm4": prof[1]})]
    return qtext, ans[0], ans[1], ans[2], steps, tools, ho


def cantilever(rng, lang, heldout):
    L = rng.choice([0.5, 0.8, 1, 1.2, 1.5, 2])
    kind = rng.choice(["point", "uniform"])
    val = rng.choice([0.5, 1, 1.5, 2, 3, 5]) if kind == "point" else rng.choice([0.5, 1, 2, 3, 4])
    b, h = rng.choice([(40, 80), (50, 100), (60, 120), (30, 60), (80, 160)])
    mat = mech.material(rng.choice(["S235", "Al6061T6", "C24"]))
    sec = mech.section_mm("rect", b=b, h=h)
    loads = [mech.Load(kind, val * 1000, L if kind == "point" else 0)]
    r = mech.beam("mensola", L, loads, mat["E"], sec.Ix * 1e-12)
    sigma = r.M_max / (sec.Wx * 1e-9) / 1e6
    ask = rng.choice(["M", "f", "s"])
    load_it = (f"una forza di {fmt(val, 'it')} kN all'estremità libera" if kind == "point"
               else f"un carico distribuito di {fmt(val, 'it')} kN/m su tutta la lunghezza")
    load_en = (f"a {fmt(val, 'en')} kN force at the free end" if kind == "point"
               else f"a uniform load of {fmt(val, 'en')} kN/m over its whole length")
    T = {
        "it": [f"Una mensola in {mat['nome']} (E = {fmt(mat['E'] / 1e9, lang)} GPa), sezione rettangolare piena "
               f"{b}×{h} mm (base × altezza), sporge di {fmt(L, lang)} m da un incastro e porta {load_it}. {{q}}",
               f"Sbalzo di {fmt(L, lang)} m, incastrato a un estremo, sezione {b}×{h} mm in {mat['nome']} "
               f"(E = {fmt(mat['E'] / 1e9, lang)} GPa), con {load_it}. {{q}}",
               f"Un braccio a sbalzo lungo {fmt(L, lang)} m, sezione piena {b} mm di base e {h} mm di altezza, "
               f"materiale {mat['nome']} con E = {fmt(mat['E'] / 1e9, lang)} GPa, sostiene {load_it}. {{q}}"],
        "en": [f"A cantilever made of {mat['nome']} (E = {fmt(mat['E'] / 1e9, lang)} GPa) with a solid "
               f"{b}×{h} mm rectangular section (width × depth) projects {fmt(L, lang)} m and carries {load_en}. {{q}}",
               f"A {fmt(L, lang)} m long cantilever, fixed at one end, {b} mm wide and {h} mm deep, "
               f"E = {fmt(mat['E'] / 1e9, lang)} GPa, supports {load_en}. {{q}}"],
    }
    Q = {"M": {"it": "Quanto vale il momento all'incastro (in valore assoluto)?",
               "en": "What is the magnitude of the fixed-end moment?"},
         "f": {"it": "Calcola l'abbassamento dell'estremità libera.", "en": "Find the deflection of the free end."},
         "s": {"it": "Qual è la tensione normale massima dovuta alla flessione?",
               "en": "Determine the maximum bending stress."}}
    tpl, ho = _pick(rng, T, lang, heldout)
    qtext = tpl.replace("{q}", Q[ask][lang])
    ans = {"M": (r.M_max / 1000, "kN*m", "kN·m"), "f": (r.deflection_max * 1000, "mm", "mm"),
           "s": (sigma, "MPa", "MPa")}[ask]
    formula_M = "P·L" if kind == "point" else "qL²/2"
    formula_f = "PL³/(3EI)" if kind == "point" else "qL⁴/(8EI)"
    steps = [f"Sezione {b}×{h}: I = bh³/12 = {fmt(sec.Ix, 'it', 4)} mm⁴, W = bh²/6 = {fmt(sec.Wx, 'it', 4)} mm³.",
             f"Momento all'incastro: M = {formula_M} = {fmt(r.M_max / 1000, 'it')} kN·m.",
             f"Tensione massima: σ = M/W = {fmt(sigma, 'it')} MPa.",
             f"Freccia all'estremo: f = {formula_f} = {fmt(r.deflection_max * 1000, 'it')} mm."]
    mat_id = next(k for k, v in mech.MATERIALS.items() if v["nome"] == mat["nome"])
    tools = [("beam_calc", {"support": "mensola", "L_m": L,
                            "loads": [{"kind": kind, "value": val, "a": L if kind == "point" else 0}],
                            "material": mat_id, "section": {"shape": "rect", "dims_mm": {"b": b, "h": h}}})]
    return qtext, ans[0], ans[1], ans[2], steps, tools, ho


def ss_udl_inverse(rng, lang, heldout):
    """Inverso: carico massimo ammissibile perché σ non superi un valore."""
    L = rng.choice([2, 3, 4, 5])
    D, t = rng.choice([(60.3, 3.2), (76.1, 3.2), (88.9, 4), (114.3, 4), (48.3, 2.9)])
    sec = mech.section_mm("tube", D=D, t=t)
    s_adm = rng.choice([140, 160, 180, 200])
    M_adm = s_adm * 1e6 * sec.Wx * 1e-9
    q_max = 8 * M_adm / L ** 2 / 1000
    T = {"it": [f"Un tubo d'acciaio Ø{fmt(D, lang)}×{fmt(t, lang)} mm è usato come trave appoggiata di luce "
                f"{fmt(L, lang)} m. Qual è il massimo carico uniformemente distribuito (in kN/m) se la tensione "
                f"di flessione non deve superare {s_adm} MPa?",
                f"Trave appoggiata in tubo tondo {fmt(D, lang)} mm di diametro esterno e {fmt(t, lang)} mm di "
                f"spessore, luce {fmt(L, lang)} m: con σ ammissibile = {s_adm} MPa, che carico distribuito massimo "
                f"può portare?",
                f"Quanti kN/m può reggere al massimo un tubo {fmt(D, lang)}×{fmt(t, lang)} mm appoggiato su "
                f"{fmt(L, lang)} m, senza superare {s_adm} MPa a flessione?"],
         "en": [f"A {fmt(D, lang)}×{fmt(t, lang)} mm steel tube is used as a simply supported beam over "
                f"{fmt(L, lang)} m. What is the maximum uniform load (kN/m) if the bending stress must not exceed "
                f"{s_adm} MPa?",
                f"Find the largest distributed load a simply supported {fmt(D, lang)} mm OD, {fmt(t, lang)} mm wall "
                f"tube spanning {fmt(L, lang)} m can carry with an allowable stress of {s_adm} MPa."]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"Modulo di resistenza del tubo: W = π(D⁴ − d⁴)/(32 D) = {fmt(sec.Wx, 'it', 4)} mm³.",
             f"Momento ammissibile: M = σ·W = {s_adm}·{fmt(sec.Wx, 'it', 4)} N·mm = {fmt(M_adm / 1000, 'it')} kN·m.",
             f"Trave appoggiata: M = qL²/8 → q = 8M/L² = {fmt(q_max, 'it')} kN/m."]
    tools = [("section_properties", {"shape": "tube", "dims_mm": {"D": D, "t": t}}),
             ("calc", {"code": f"W = {sec.Wx:.6g}*mm3\nM = ({s_adm}*MPa*W).to(kN*m)\nq = (8*M/({L}*m)**2).to(kN/m)\nq"})]
    return tpl, q_max, "kN/m", "kN/m", steps, tools, ho


def section_props(rng, lang, heldout):
    shape = rng.choice(["rect", "tube", "rect_tube", "I"])
    if shape == "rect":
        dims = {"b": rng.choice([20, 30, 40, 50, 60]), "h": rng.choice([40, 60, 80, 100, 120])}
        desc_it, desc_en = f"rettangolare piena {dims['b']}×{dims['h']} mm (b × h)", \
            f"solid rectangular {dims['b']}×{dims['h']} mm (b × h)"
    elif shape == "tube":
        dims = {"D": rng.choice([33.7, 42.4, 48.3, 60.3, 76.1]), "t": rng.choice([2, 2.6, 3.2, 4])}
        desc_it = f"tubo tondo Ø{fmt(dims['D'], 'it')} mm con spessore {fmt(dims['t'], 'it')} mm"
        desc_en = f"round tube, {fmt(dims['D'], 'en')} mm OD, {fmt(dims['t'], 'en')} mm wall"
    elif shape == "rect_tube":
        dims = {"B": rng.choice([30, 40, 50, 60]), "H": rng.choice([40, 60, 80, 100]), "t": rng.choice([2, 3, 4])}
        desc_it = f"tubolare rettangolare {dims['B']}×{dims['H']}×{dims['t']} mm (base, altezza, spessore)"
        desc_en = f"rectangular hollow section {dims['B']}×{dims['H']}×{dims['t']} mm (width, depth, wall)"
    else:
        dims = {"h": rng.choice([100, 120, 160, 200]), "b": rng.choice([55, 64, 82, 100]),
                "tw": rng.choice([4.1, 4.4, 5, 5.6]), "tf": rng.choice([5.7, 6.3, 7.4, 8.5])}
        desc_it = (f"doppio T saldato: altezza {dims['h']} mm, ali {dims['b']}×{fmt(dims['tf'], 'it')} mm, "
                   f"anima {fmt(dims['tw'], 'it')} mm (trascura i raccordi)")
        desc_en = (f"welded I-section: depth {dims['h']} mm, flanges {dims['b']}×{fmt(dims['tf'], 'en')} mm, "
                   f"web {fmt(dims['tw'], 'en')} mm (ignore fillets)")
    sec = mech.section_mm(shape, **dims)
    ask = rng.choice(["I", "W", "A"])
    T = {"it": ["Per una sezione {d}, {q}", "Sezione: {d}. {q}", "Data la sezione {d}, {q}"],
         "en": ["For a {d} section, {q}", "Section: {d}. {q}"]}
    Q = {"I": {"it": "calcola il momento d'inerzia rispetto all'asse baricentrico orizzontale (in mm⁴).",
               "en": "compute the second moment of area about the horizontal centroidal axis (mm⁴)."},
         "W": {"it": "calcola il modulo di resistenza a flessione attorno all'asse orizzontale (in mm³).",
               "en": "find the elastic section modulus about the horizontal axis (mm³)."},
         "A": {"it": "quanto vale l'area (in mm²)?", "en": "what is the cross-sectional area (mm²)?"}}
    tpl, ho = _pick(rng, T, lang, heldout)
    qtext = tpl.format(d=desc_it if lang == "it" else desc_en, q=Q[ask][lang])
    ans = {"I": (sec.Ix, "mm**4", "mm⁴"), "W": (sec.Wx, "mm**3", "mm³"), "A": (sec.A, "mm**2", "mm²")}[ask]
    steps = [f"Area: A = {fmt(sec.A, 'it', 4)} mm².", f"Momento d'inerzia: Ix = {fmt(sec.Ix, 'it', 4)} mm⁴.",
             f"Modulo di resistenza: Wx = Ix/(h/2) = {fmt(sec.Wx, 'it', 4)} mm³."]
    return qtext, ans[0], ans[1], ans[2], steps, [("section_properties", {"shape": shape, "dims_mm": dims})], ho


def shaft(rng, lang, heldout):
    P = rng.choice([0.75, 1.5, 2.2, 4, 5.5, 7.5, 11, 15])
    n = rng.choice([700, 960, 1450, 2900])
    T_ = mech.shaft_power_torque(P * 1000, n)
    ask = rng.choice(["T", "tau", "d"])
    # diametro plausibile per quella coppia: tensione tra 10 e 90 MPa
    ok = [x for x in (12, 16, 20, 25, 30, 35, 40, 50, 60)
          if 10 <= mech.torsion_solid(T_, x / 1000)["tau_max_Pa"] / 1e6 <= 90] or [20]
    d = rng.choice(ok)
    tau = mech.torsion_solid(T_, d / 1000)["tau_max_Pa"] / 1e6
    tau_adm = rng.choice([30, 40, 50, 60])
    d_min = (16 * T_ / (math.pi * tau_adm * 1e6)) ** (1 / 3) * 1000
    if ask == "T":
        q = {"it": [f"Un motore da {fmt(P, lang)} kW gira a {n} giri/min. Che coppia trasmette all'albero (in N·m)?",
                    f"Che momento torcente arriva su un albero mosso da {fmt(P, lang)} kW a {n} rpm?",
                    f"Potenza {fmt(P, lang)} kW, velocità {n} giri al minuto: quanto vale la coppia?"],
             "en": [f"A {fmt(P, lang)} kW motor runs at {n} rpm. What torque does the shaft carry (N·m)?",
                    f"Find the torque transmitted at {n} rpm by a {fmt(P, lang)} kW drive."]}
        ans = (T_, "N*m", "N·m")
    elif ask == "tau":
        q = {"it": [f"Un albero pieno di {d} mm trasmette {fmt(P, lang)} kW a {n} giri/min. Qual è la tensione "
                    f"tangenziale massima?",
                    f"Albero in acciaio Ø{d} mm, {fmt(P, lang)} kW a {n} rpm: calcola τ max per torsione.",
                    f"Che tensione di torsione massima c'è in un albero tondo pieno da {d} mm che porta "
                    f"{fmt(P, lang)} kW a {n} giri al minuto?"],
             "en": [f"A {d} mm solid shaft transmits {fmt(P, lang)} kW at {n} rpm. Find the maximum shear stress.",
                    f"Compute the peak torsional shear stress in a {d} mm solid shaft carrying {fmt(P, lang)} kW "
                    f"at {n} rpm."]}
        ans = (tau, "MPa", "MPa")
    else:
        q = {"it": [f"Che diametro minimo (in mm) deve avere un albero pieno che trasmette {fmt(P, lang)} kW a {n} "
                    f"giri/min, se la tensione tangenziale ammissibile è {tau_adm} MPa?",
                    f"Dimensiona a torsione un albero pieno: {fmt(P, lang)} kW, {n} rpm, τ ammissibile {tau_adm} MPa. "
                    f"Diametro minimo?",
                    f"Quanto deve essere grosso, come minimo, un albero tondo pieno per {fmt(P, lang)} kW a {n} "
                    f"giri senza superare {tau_adm} MPa di taglio?"],
             "en": [f"What minimum diameter (mm) must a solid shaft have to transmit {fmt(P, lang)} kW at {n} rpm "
                    f"with an allowable shear stress of {tau_adm} MPa?",
                    f"Size a solid shaft for {fmt(P, lang)} kW at {n} rpm, allowable τ = {tau_adm} MPa: minimum "
                    f"diameter?"]}
        ans = (d_min, "mm", "mm")
    tpl, ho = _pick(rng, q, lang, heldout)
    steps = [f"Coppia: T = P/ω, ω = 2πn/60 → T = {fmt(T_, 'it')} N·m."]
    if ask == "tau":
        steps.append(f"Albero pieno: τ = 16T/(πd³) = {fmt(tau, 'it')} MPa.")
    if ask == "d":
        steps.append(f"Da τ = 16T/(πd³) ≤ τ_amm: d ≥ (16T/(π τ_amm))^(1/3) = {fmt(d_min, 'it')} mm.")
    tools = [("mech_formula", {"name": "coppia_da_potenza", "params": {"P": P * 1000, "rpm": n}})]
    if ask == "tau":
        tools.append(("mech_formula", {"name": "torsione_piena", "params": {"T": T_, "d": d / 1000}}))
    if ask == "d":
        tools.append(("calc", {"code": f"T = {T_:.6g}*Nm\nd = ((16*T/(pi*{tau_adm}*MPa))**(1/3)).to(mm)\nd"}))
    return tpl, ans[0], ans[1], ans[2], steps, tools, ho


def buckling(rng, lang, heldout):
    L = rng.choice([1, 1.5, 2, 2.5, 3, 4])
    K, vincoli_it, vincoli_en = rng.choice([(1.0, "incernierata a entrambi gli estremi", "pinned at both ends"),
                                            (2.0, "incastrata alla base e libera in cima", "fixed at the base and free at the top"),
                                            (0.5, "incastrata a entrambi gli estremi", "fixed at both ends"),
                                            (0.7, "incastrata alla base e incernierata in cima", "fixed at the base and pinned at the top")])
    D, t = rng.choice([(42.4, 2.6), (48.3, 3.2), (60.3, 3.2), (76.1, 3.6), (88.9, 4)])
    sec = mech.section_mm("tube", D=D, t=t)
    Pcr = mech.euler_buckling(210e9, sec.Ix * 1e-12, L, K) / 1000
    T = {"it": [f"Un'asta in tubo d'acciaio Ø{fmt(D, lang)}×{fmt(t, lang)} mm (E = 210 GPa), lunga {fmt(L, lang)} m, è "
                f"{vincoli_it}. Qual è il carico critico euleriano?",
                f"Colonna lunga {fmt(L, lang)} m, {vincoli_it}, in tubo {fmt(D, lang)}×{fmt(t, lang)} mm, E = 210 GPa: "
                f"calcola il carico di punta critico secondo Eulero.",
                f"Che carico assiale fa sbandare (Eulero) un tubo {fmt(D, lang)}×{fmt(t, lang)} mm di {fmt(L, lang)} m "
                f"{vincoli_it}? E = 210 GPa."],
         "en": [f"A steel tube strut {fmt(D, lang)}×{fmt(t, lang)} mm (E = 210 GPa), {fmt(L, lang)} m long, is "
                f"{vincoli_en}. Find the Euler critical load.",
                f"Compute the Euler buckling load of a {fmt(L, lang)} m column {vincoli_en}, made of a "
                f"{fmt(D, lang)}×{fmt(t, lang)} mm tube, E = 210 GPa."]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"Momento d'inerzia del tubo: I = π(D⁴ − d⁴)/64 = {fmt(sec.Ix, 'it', 4)} mm⁴.",
             f"Lunghezza libera d'inflessione: L0 = K·L = {fmt(K, 'it')}·{fmt(L, 'it')} = {fmt(K * L, 'it')} m.",
             f"Eulero: Pcr = π² E I / L0² = {fmt(Pcr, 'it')} kN."]
    tools = [("section_properties", {"shape": "tube", "dims_mm": {"D": D, "t": t}}),
             ("mech_formula", {"name": "eulero", "params": {"E": 210e9, "I": sec.Ix * 1e-12, "L": L, "K": K}})]
    return tpl, Pcr, "kN", "kN", steps, tools, ho


def vessel(rng, lang, heldout):
    p = rng.choice([4, 6, 8, 10, 12, 16])
    Dm = rng.choice([200, 300, 400, 500, 600])
    t = rng.choice([2, 3, 4, 5, 6])
    r = Dm / 2
    hoop = mech.thin_vessel(p * 1e5, r / 1000, t / 1000)["sigma_hoop_Pa"] / 1e6
    s_adm = rng.choice([100, 120, 140])
    t_min = p * 0.1 * r / s_adm
    ask = rng.choice(["hoop", "t"])
    if ask == "hoop":
        T = {"it": [f"Un serbatoio cilindrico d'aria compressa ha diametro medio {Dm} mm e parete di {t} mm. A "
                    f"{p} bar, quanto vale la tensione circonferenziale (parete sottile)?",
                    f"Cilindro a parete sottile, Ø medio {Dm} mm, spessore {t} mm, pressione {p} bar: calcola σ "
                    f"circonferenziale.",
                    f"Che tensione di cerchio c'è nel mantello di un serbatoio da {Dm} mm di diametro con lamiera da "
                    f"{t} mm, gonfiato a {p} bar?"],
             "en": [f"A thin-walled cylindrical air receiver has a mean diameter of {Dm} mm and a {t} mm wall. At "
                    f"{p} bar, what is the hoop stress?",
                    f"Find the circumferential stress in a {Dm} mm mean-diameter cylinder, {t} mm thick, at {p} bar."]}
        ans = (hoop, "MPa", "MPa")
    else:
        T = {"it": [f"Che spessore minimo serve per il mantello di un serbatoio cilindrico di diametro medio {Dm} mm "
                    f"a {p} bar, con tensione ammissibile {s_adm} MPa (formula della parete sottile, senza "
                    f"sovraspessori)?",
                    f"Dimensiona lo spessore di un recipiente cilindrico: Ø {Dm} mm, {p} bar, σ amm = {s_adm} MPa.",
                    f"Quanto spessa deve essere almeno la lamiera di un cilindro da {Dm} mm a {p} bar se non si "
                    f"vogliono superare {s_adm} MPa?"],
             "en": [f"What minimum wall thickness does a cylindrical vessel of {Dm} mm mean diameter need at {p} bar "
                    f"with an allowable stress of {s_adm} MPa (thin-wall formula, no corrosion allowance)?",
                    f"Size the shell thickness of a {Dm} mm cylinder at {p} bar, allowable stress {s_adm} MPa."]}
        ans = (t_min, "mm", "mm")
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"p = {p} bar = {fmt(p * 0.1, 'it')} MPa; r = {fmt(r, 'it')} mm.",
             f"Parete sottile: σ_circ = p·r/t = {fmt(hoop, 'it')} MPa (con t = {t} mm).",
             f"Spessore minimo: t = p·r/σ_amm = {fmt(t_min, 'it')} mm (poi si aggiungono sovraspessore di corrosione "
             f"e si arrotonda alla lamiera commerciale)."]
    tools = [("mech_formula", {"name": "recipiente_cilindrico", "params": {"p": p * 1e5, "r": r / 1000,
                                                                          "t": t / 1000}})]
    if ask == "t":
        tools = [("calc", {"code": f"t = ({p}*bar*{r}*mm/({s_adm}*MPa)).to(mm)\nt"})]
    return tpl, ans[0], ans[1], ans[2], steps, tools, ho


def thermal(rng, lang, heldout):
    mat = mech.material(rng.choice(["S235", "AISI304", "Al6061T6"]))
    L = rng.choice([1, 2, 3, 5, 6, 10])
    dT = rng.choice([20, 30, 40, 50, 60, 80])
    ask = rng.choice(["dL", "sigma"])
    dL = mech.thermal_elongation(mat["alpha"], L, dT) * 1000
    sig = mech.thermal_stress_restrained(mat["E"], mat["alpha"], dT) / 1e6
    al = f"{mat['alpha'] * 1e6:.3g}".replace(".", "," if lang == "it" else ".")
    if ask == "dL":
        T = {"it": [f"Una barra in {mat['nome']} (α = {al}·10⁻⁶ 1/K) lunga {L} m si scalda di {dT} °C. Di quanto si "
                    f"allunga?",
                    f"Dilatazione termica: profilo di {L} m in {mat['nome']}, α = {al}·10⁻⁶ /K, ΔT = {dT} K. Allungamento?",
                    f"Quanti millimetri guadagna un tubo in {mat['nome']} di {L} m (α = {al}·10⁻⁶ 1/K) passando da "
                    f"20 °C a {20 + dT} °C?"],
             "en": [f"A {L} m bar of {mat['nome']} (α = {al}×10⁻⁶ 1/K) is heated by {dT} °C. How much does it "
                    f"lengthen?",
                    f"Find the thermal elongation of a {L} m {mat['nome']} member, α = {al}×10⁻⁶ /K, ΔT = {dT} K."]}
        ans = (dL, "mm", "mm")
    else:
        e = f"{mat['E'] / 1e9:.3g}".replace(".", "," if lang == "it" else ".")
        T = {"it": [f"Una barra in {mat['nome']} (E = {e} GPa, α = {al}·10⁻⁶ 1/K) è bloccata tra due pareti rigide e "
                    f"si scalda di {dT} °C. Che tensione di compressione nasce (in valore assoluto)?",
                    f"Elemento in {mat['nome']} vincolato a non dilatarsi, ΔT = +{dT} K, E = {e} GPa, α = {al}·10⁻⁶ /K: "
                    f"calcola la tensione termica.",
                    f"Che sforzo assiale per unità di area nasce in un tirante di {mat['nome']} impedito di allungarsi "
                    f"quando la temperatura sale di {dT} gradi? E = {e} GPa, α = {al}·10⁻⁶ 1/K."],
             "en": [f"A {mat['nome']} bar (E = {e} GPa, α = {al}×10⁻⁶ 1/K) is fixed between rigid walls and heated by "
                    f"{dT} °C. What is the magnitude of the thermal stress?",
                    f"Fully restrained {mat['nome']} member, ΔT = +{dT} K, E = {e} GPa, α = {al}×10⁻⁶ /K: find the "
                    f"stress."]}
        ans = (sig, "MPa", "MPa")
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"Allungamento libero: ΔL = α·L·ΔT = {fmt(dL, 'it')} mm.",
             f"Se impedito: σ = E·α·ΔT = {fmt(sig, 'it')} MPa (compressione)."]
    name = "dilatazione_termica" if ask == "dL" else "tensione_termica_impedita"
    params = {"alpha": mat["alpha"], "L": L, "dT": dT} if ask == "dL" else {"E": mat["E"], "alpha": mat["alpha"],
                                                                            "dT": dT}
    return tpl, ans[0], ans[1], ans[2], steps, [("mech_formula", {"name": name, "params": params})], ho


def bolts(rng, lang, heldout):
    F = rng.choice([5, 8, 10, 12, 15, 20, 30])
    d = rng.choice([6, 8, 10, 12, 16])
    planes = rng.choice([1, 2])
    nb = rng.choice([1, 2, 3, 4])
    tau = mech.bolt_shear_stress(F * 1000, d / 1000, planes, nb) / 1e6
    tau_adm = rng.choice([80, 100, 120, 150])
    need = math.ceil(F * 1000 / (planes * math.pi * d ** 2 / 4 * tau_adm))
    ask = rng.choice(["tau", "n"])
    piani_it = "una sezione resistente" if planes == 1 else "due sezioni resistenti (doppio taglio)"
    piani_en = "single shear" if planes == 1 else "double shear"
    if ask == "tau":
        T = {"it": [f"Un giunto con {nb} bullon{'e' if nb == 1 else 'i'} da {d} mm di diametro (gambo pieno), ciascuno "
                    f"con {piani_it}, trasmette {F} kN. Quanto vale la tensione tangenziale media nei bulloni?",
                    f"Unione bullonata: {nb} × M{d} (sezione del gambo), {piani_it}, forza {F} kN. τ media?",
                    f"Quanto è sollecitato a taglio ogni bullone Ø{d} di un collegamento con {nb} bulloni e "
                    f"{piani_it} che porta {F} kN?"],
             "en": [f"A joint with {nb} bolt{'s' if nb > 1 else ''} of {d} mm shank diameter in {piani_en} carries "
                    f"{F} kN. What is the average shear stress in the bolts?",
                    f"Bolted connection: {nb} × {d} mm shank, {piani_en}, load {F} kN. Find the mean shear stress."]}
        ans = (tau, "MPa", "MPa")
    else:
        T = {"it": [f"Quanti bulloni da {d} mm (gambo pieno, {piani_it}) servono al minimo per trasmettere {F} kN con "
                    f"tensione tangenziale ammissibile {tau_adm} MPa?",
                    f"Numero minimo di bulloni Ø{d}, {piani_it}, per {F} kN con τ amm = {tau_adm} MPa?",
                    f"Devo collegare due piatti che si scambiano {F} kN usando bulloni da {d} mm ({piani_it}): con "
                    f"{tau_adm} MPa ammissibili a taglio, quanti bulloni metto come minimo?"],
             "en": [f"How many {d} mm bolts ({piani_en}, full shank) are needed at least to carry {F} kN with an "
                    f"allowable shear stress of {tau_adm} MPa?",
                    f"Minimum number of {d} mm bolts in {piani_en} for {F} kN, allowable τ = {tau_adm} MPa?"]}
        ans = (float(need), "", "bulloni" if lang == "it" else "bolts")
    tpl, ho = _pick(rng, T, lang, heldout)
    A1 = math.pi * d ** 2 / 4
    steps = [f"Area del gambo: A = πd²/4 = {fmt(A1, 'it')} mm².",
             f"τ media = F / (n_bulloni · n_piani · A) = {fmt(tau, 'it')} MPa (con {nb} bulloni).",
             f"Bulloni necessari: n ≥ F/(n_piani·A·τ_amm) = {fmt(F * 1000 / (planes * A1 * tau_adm), 'it')} → {need}."]
    tools = [("mech_formula", {"name": "taglio_bulloni", "params": {"F": F * 1000, "d": d / 1000, "n_planes": planes,
                                                                   "n_bolts": nb}})]
    if ask == "n":
        tools = [("calc", {"code": f"n = (({F}*kN)/({planes}*pi*({d}*mm)**2/4*{tau_adm}*MPa)).to('')\nceil(n.magnitude)"})]
    return tpl, ans[0], ans[1], ans[2], steps, tools, ho


def spring(rng, lang, heldout):
    d = rng.choice([1, 1.5, 2, 2.5, 3, 4])
    D = round(d * rng.choice([5, 6, 7, 8, 10]), 1)        # indice di molla D/d realistico (4-12)
    n = rng.choice([5, 6, 8, 10, 12])
    G = 79.3e9
    k = mech.spring_rate_helical(G, d / 1000, D / 1000, n) / 1000   # N/mm
    F = rng.choice([20, 50, 80, 100, 150])
    ask = rng.choice(["k", "x"])
    if ask == "k":
        T = {"it": [f"Molla di compressione in acciaio armonico (G = 79,3 GPa): filo Ø{fmt(d, lang)} mm, diametro "
                    f"medio {D} mm, {n} spire attive. Rigidezza (N/mm)?",
                    f"Calcola la costante elastica di una molla elicoidale con d = {fmt(d, lang)} mm, D = {D} mm, "
                    f"n = {n}, G = 79,3 GPa.",
                    f"Quanti newton per millimetro ha una molla a elica fatta con filo da {fmt(d, lang)} mm avvolto su "
                    f"{D} mm medi, {n} spire utili, G 79,3 GPa?"],
             "en": [f"A compression spring of music wire (G = 79.3 GPa) has a {fmt(d, lang)} mm wire, {D} mm mean "
                    f"coil diameter and {n} active coils. Find the spring rate (N/mm).",
                    f"Compute the stiffness of a helical spring: d = {fmt(d, lang)} mm, D = {D} mm, n = {n}, "
                    f"G = 79.3 GPa."]}
        ans = (k, "N/mm", "N/mm")
    else:
        T = {"it": [f"Di quanto si comprime una molla (filo {fmt(d, lang)} mm, Ø medio {D} mm, {n} spire attive, "
                    f"G = 79,3 GPa) sotto {F} N?",
                    f"Molla elicoidale d = {fmt(d, lang)} mm, D = {D} mm, n = {n}, G = 79,3 GPa, carico {F} N: freccia?",
                    f"Che corsa fa una molla di compressione con {n} spire attive, filo {fmt(d, lang)} mm, diametro "
                    f"medio {D} mm (G 79,3 GPa) se la spingo con {F} N?"],
             "en": [f"How much does a spring (wire {fmt(d, lang)} mm, mean diameter {D} mm, {n} active coils, "
                    f"G = 79.3 GPa) compress under {F} N?",
                    f"Helical spring d = {fmt(d, lang)} mm, D = {D} mm, n = {n}, G = 79.3 GPa, load {F} N: deflection?"]}
        ans = (F / k, "mm", "mm")
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"Rigidezza: k = G d⁴ / (8 D³ n) = {fmt(k, 'it')} N/mm.", f"Freccia: x = F/k = {fmt(F / k, 'it')} mm."]
    tools = [("mech_formula", {"name": "molla_elicoidale", "params": {"G": G, "d": d / 1000, "D": D / 1000, "n": n}})]
    return tpl, ans[0], ans[1], ans[2], steps, tools, ho


def hydro(rng, lang, heldout):
    h = rng.choice([1, 2, 3, 5, 8, 10])
    rho = rng.choice([(1000, "acqua", "water"), (1025, "acqua di mare", "seawater"), (850, "olio", "oil")])
    p = mech.hydrostatic_pressure(rho[0], h) / 1000
    w, hh = rng.choice([(0.5, 0.5), (1, 1), (0.8, 1.2), (1, 2)])
    ask = rng.choice(["p", "F"])
    # paratoia rettangolare verticale con il lato superiore in superficie: F = ρ g (hh/2) · w · hh
    F = rho[0] * mech.G0 * hh / 2 * w * hh / 1000
    if ask == "p":
        T = {"it": [f"Che pressione relativa c'è a {h} m di profondità in {rho[1]} (ρ = {rho[0]} kg/m³)?",
                    f"Pressione idrostatica a {h} m sotto il pelo libero di {rho[1]}, densità {rho[0]} kg/m³ (in kPa)?",
                    f"Quanti kPa misura un manometro sul fondo di una vasca di {rho[1]} ({rho[0]} kg/m³) profonda {h} m?"],
             "en": [f"What gauge pressure is there {h} m deep in {rho[2]} (ρ = {rho[0]} kg/m³)?",
                    f"Find the hydrostatic pressure (kPa) {h} m below the free surface of {rho[2]}, density "
                    f"{rho[0]} kg/m³."]}
        ans = (p, "kPa", "kPa")
    else:
        T = {"it": [f"Una paratoia rettangolare verticale larga {fmt(w, lang)} m e alta {fmt(hh, lang)} m ha il lato "
                    f"superiore al pelo libero di {rho[1]} (ρ = {rho[0]} kg/m³). Che spinta totale riceve?",
                    f"Spinta idrostatica su una portella verticale {fmt(w, lang)}×{fmt(hh, lang)} m (larghezza × "
                    f"altezza) che parte dalla superficie, liquido {rho[1]} a {rho[0]} kg/m³?",
                    f"Con che forza preme il {rho[1]} ({rho[0]} kg/m³) su una chiusa verticale di "
                    f"{fmt(w, lang)} m di larghezza immersa per {fmt(hh, lang)} m dal pelo libero?"],
             "en": [f"A vertical rectangular gate {fmt(w, lang)} m wide and {fmt(hh, lang)} m high has its top edge at "
                    f"the free surface of {rho[2]} (ρ = {rho[0]} kg/m³). Find the total hydrostatic force.",
                    f"Total force on a vertical {fmt(w, lang)}×{fmt(hh, lang)} m gate (width × height) starting at the "
                    f"surface, {rho[2]} at {rho[0]} kg/m³?"]}
        ans = (F, "kN", "kN")
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"p = ρ g h = {rho[0]}·9,81·{fmt(h, 'it')} = {fmt(p, 'it')} kPa.",
             f"Paratoia: F = p_baricentro · A = ρ g (h/2) · b · h = {fmt(F, 'it')} kN."]
    tools = ([("mech_formula", {"name": "pressione_idrostatica", "params": {"rho": rho[0], "h": h}})] if ask == "p"
             else [("calc", {"code": f"F = ({rho[0]}*kg/m3*g0*({hh}*m/2)*{w}*m*{hh}*m).to(kN)\nF"})])
    return tpl, ans[0], ans[1], ans[2], steps, tools, ho


def conduction(rng, lang, heldout):
    k = rng.choice([(0.04, "lana di roccia", "mineral wool"), (0.8, "mattone pieno", "solid brick"),
                    (1.7, "calcestruzzo", "concrete"), (0.13, "legno di abete", "spruce wood")])
    A = rng.choice([1, 5, 10, 20])
    dT = rng.choice([10, 15, 20, 25])
    s = rng.choice([0.05, 0.1, 0.2, 0.3])
    Q = mech.conduction_heat_flow(k[0], A, dT, s)
    T = {"it": [f"Una parete di {k[1]} (λ = {fmt(k[0], lang)} W/(m·K)) spessa {fmt(s * 100, lang)} cm e di {A} m² separa "
                f"due ambienti con {dT} °C di differenza. Quanto calore passa (regime stazionario, solo conduzione)?",
                f"Flusso termico per conduzione: λ = {fmt(k[0], lang)} W/mK, spessore {fmt(s, lang)} m, area {A} m², "
                f"ΔT = {dT} K. Potenza (W)?",
                f"Quanti watt perde un pannello di {k[1]} di {A} m², spessore {fmt(s * 100, lang)} cm, "
                f"λ {fmt(k[0], lang)} W/(m K), con {dT} gradi di differenza tra le facce?"],
         "en": [f"A {fmt(s * 100, lang)} cm thick wall of {k[2]} (k = {fmt(k[0], lang)} W/(m·K)) with an area of {A} m² "
                f"separates two spaces {dT} °C apart. What is the steady conductive heat flow?",
                f"Conduction: k = {fmt(k[0], lang)} W/mK, thickness {fmt(s, lang)} m, area {A} m², ΔT = {dT} K. Heat flow (W)?"]}
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"Fourier: Q = λ A ΔT / s = {fmt(k[0], 'it')}·{A}·{dT}/{fmt(s, 'it')} = {fmt(Q, 'it')} W."]
    return tpl, Q, "W", "W", steps, [("mech_formula", {"name": "conduzione", "params": {"k": k[0], "A": A, "dT": dT,
                                                                                         "L": s}})], ho


def combined(rng, lang, heldout):
    s = rng.choice([60, 80, 100, 120, 150, 200])
    t = rng.choice([20, 30, 40, 50, 60, 80])
    vm = mech.von_mises(s, 0, t)
    mat = _mat(rng)
    sf = mat["fy"] / 1e6 / vm
    ask = rng.choice(["vm", "sf"])
    if ask == "vm":
        T = {"it": [f"In un punto di un albero c'è una tensione normale di {s} MPa e una tangenziale di {t} MPa. "
                    f"Quanto vale la tensione equivalente di von Mises?",
                    f"σ = {s} MPa, τ = {t} MPa (stato piano, σy = 0): calcola σ_eq secondo von Mises.",
                    f"Flessione e torsione insieme: {s} MPa normali e {t} MPa di taglio. Tensione ideale (von Mises)?"],
             "en": [f"At a point in a shaft the normal stress is {s} MPa and the shear stress is {t} MPa. Find the "
                    f"von Mises equivalent stress.",
                    f"σ = {s} MPa, τ = {t} MPa (plane stress, σy = 0): compute the von Mises stress."]}
        ans = (vm, "MPa", "MPa")
    else:
        T = {"it": [f"Un componente in {mat['nome']} (fy = {mat['fy'] / 1e6:.0f} MPa) ha σ = {s} MPa e τ = {t} MPa nel "
                    f"punto più sollecitato. Qual è il coefficiente di sicurezza allo snervamento secondo von Mises?",
                    f"Con fy = {mat['fy'] / 1e6:.0f} MPa, σ = {s} MPa e τ = {t} MPa: coefficiente di sicurezza (von Mises)?",
                    f"Di quanto è lontano dallo snervamento un pezzo in {mat['nome']} con {s} MPa normali e {t} MPa di "
                    f"taglio? Dai il fattore di sicurezza con von Mises (fy {mat['fy'] / 1e6:.0f} MPa)."],
             "en": [f"A {mat['nome']} part (fy = {mat['fy'] / 1e6:.0f} MPa) has σ = {s} MPa and τ = {t} MPa at the "
                    f"critical point. Find the factor of safety against yielding (von Mises).",
                    f"fy = {mat['fy'] / 1e6:.0f} MPa, σ = {s} MPa, τ = {t} MPa: von Mises safety factor?"]}
        ans = (sf, "", "")
    tpl, ho = _pick(rng, T, lang, heldout)
    steps = [f"von Mises: σ_eq = √(σ² + 3τ²) = √({s}² + 3·{t}²) = {fmt(vm, 'it')} MPa.",
             f"Coefficiente di sicurezza: n = fy/σ_eq = {fmt(sf, 'it')}."]
    return tpl, ans[0], ans[1], ans[2], steps, [("mech_formula", {"name": "von_mises",
                                                                  "params": {"sx": s * 1e6, "txy": t * 1e6}})], ho


def dynamics(rng, lang, heldout):
    ask = rng.choice(["fall", "proj", "ke"])
    if ask == "fall":
        h = rng.choice([1, 2, 5, 10, 20])
        v = math.sqrt(2 * mech.G0 * h)
        T = {"it": [f"Un oggetto cade da fermo da {h} m di altezza (senza attrito dell'aria). Con che velocità tocca terra?",
                    f"Caduta libera da {h} m: velocità all'impatto?",
                    f"Lascio cadere un attrezzo dal ponteggio, a {h} metri: a che velocità arriva a terra?"],
             "en": [f"An object falls from rest from a height of {h} m (no air drag). At what speed does it hit the ground?",
                    f"Free fall from {h} m: impact speed?"]}
        ans, unit, lab = v, "m/s", "m/s"
        steps = [f"Conservazione dell'energia: m g h = ½ m v² → v = √(2 g h) = {fmt(v, 'it')} m/s."]
        tools = [("calc", {"code": f"v = ((2*g0*{h}*m)**0.5).to(m/s)\nv"})]
    elif ask == "proj":
        v0 = rng.choice([10, 15, 20, 25, 30])
        a = rng.choice([15, 30, 45, 60])
        r = mech.projectile(v0, a)
        T = {"it": [f"Un proiettile parte da terra a {v0} m/s con un angolo di {a}° sull'orizzontale. Quanto è la "
                    f"gittata (stessa quota, senza aria)?",
                    f"Lancio a {v0} m/s, {a}° di elevazione, terreno piano, niente resistenza dell'aria: distanza di atterraggio?",
                    f"A che distanza ricade una palla calciata a {v0} m/s con {a} gradi di alzo?"],
             "en": [f"A projectile is launched from the ground at {v0} m/s, {a}° above horizontal. Find its range "
                    f"(level ground, no drag).",
                    f"Launch at {v0} m/s and {a}°: horizontal range on level ground?"]}
        ans, unit, lab = r["gittata_m"], "m", "m"
        steps = [f"Gittata: R = v0² sin(2α)/g = {v0}²·sin({2 * a}°)/9,81 = {fmt(ans, 'it')} m."]
        tools = [("mech_formula", {"name": "moto_parabolico", "params": {"v0": v0, "angle_deg": a}})]
    else:
        m = rng.choice([800, 1200, 1500, 2000])
        v = rng.choice([30, 50, 70, 90, 110])
        ke = mech.kinetic_energy(m, v / 3.6) / 1000
        T = {"it": [f"Un'auto di {m} kg viaggia a {v} km/h. Quanta energia cinetica ha (in kJ)?",
                    f"Energia cinetica di un veicolo da {m} kg a {v} km/h?",
                    f"Quanti kJ deve dissipare il freno per fermare {m} kg che vanno a {v} km/h?"],
             "en": [f"A {m} kg car travels at {v} km/h. How much kinetic energy does it have (kJ)?",
                    f"Kinetic energy of a {m} kg vehicle at {v} km/h?"]}
        ans, unit, lab = ke, "kJ", "kJ"
        steps = [f"v = {v}/3,6 = {fmt(v / 3.6, 'it')} m/s; E = ½ m v² = {fmt(ke, 'it')} kJ."]
        tools = [("calc", {"code": f"E = (0.5*{m}*kg*({v}*km/hour)**2).to(kJ)\nE"})]
    tpl, ho = _pick(rng, T, lang, heldout)
    return tpl, ans, unit, lab, steps, tools, ho


FAMILIES = {f.__name__: f for f in (ss_point, ss_udl, cantilever, ss_udl_inverse, section_props, shaft, buckling,
                                    vessel, thermal, bolts, spring, hydro, conduction, combined, dynamics)}


def generate(n: int, seed: int = 0, heldout: bool = False, langs: tuple[str, ...] = ("it", "en"),
             families: list[str] | None = None, it_share: float = 0.6, catalog: dict | None = None,
             domain: str = "meccanica", rel_tol: float = 0.015) -> list[Problem]:
    """n problemi riproducibili. heldout=True: solo le frasi riservate (per il banco di prova)."""
    rng = random.Random(seed)
    catalog = catalog or FAMILIES
    fams = [catalog[f] for f in (families or list(catalog))]
    out: list[Problem] = []
    seen: set[str] = set()
    tries = 0
    while len(out) < n and tries < n * 20:
        tries += 1
        f = fams[len(out) % len(fams)] if rng.random() < 0.5 else rng.choice(fams)
        lang = "it" if ("it" in langs and (len(langs) == 1 or rng.random() < it_share)) else "en"
        q, ans, unit, lab, steps, tools, ho = f(rng, lang, heldout)
        key = hashlib.sha1(q.encode()).hexdigest()[:12]
        if key in seen:
            continue
        seen.add(key)
        out.append(Problem(id=f"{f.__name__}-{key}", family=f.__name__, lang=lang, question=q, answer=float(ans),
                           unit=unit, unit_label=lab, steps=steps, tools=tools, heldout=ho, domain=domain,
                           rel_tol=rel_tol))
    return out


def solution_text(p: Problem) -> str:
    """Soluzione svolta (per l'addestramento senza strumenti): passaggi + riga finale verificabile."""
    lines = ["Soluzione:", *[f"- {s}" for s in p.steps]]
    # la spiegazione è sempre in italiano (la lingua di Alfred); la riga finale è quella che si verifica
    lines.append(f"\nRisposta: {fmt(p.answer, 'it', 4)} {p.unit_label}".rstrip())
    return "\n".join(lines)
