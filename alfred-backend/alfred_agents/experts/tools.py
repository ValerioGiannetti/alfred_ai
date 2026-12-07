"""Strumenti dell'esperto di meccanica: ogni numero passa da qui (formule verificate o calcolatore), le
conoscenze dalla biblioteca con le fonti."""
from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from . import compute, mech
from .corpus import read_status
from .library import format_passages

_library = None
_corpus_dir: str | None = None


def configure(library=None, corpus_dir: str | None = None) -> None:
    global _library, _corpus_dir
    _library = library
    _corpus_dir = corpus_dir


def _fmt(v, digits: int = 4):
    if isinstance(v, float):
        if v == 0 or not math.isfinite(v):
            return v
        return float(f"{v:.{digits}g}")
    if isinstance(v, dict):
        return {k: _fmt(x, digits) for k, x in v.items()}
    if isinstance(v, list):
        return [_fmt(x, digits) for x in v]
    return v


def _dump(d: dict) -> str:
    return json.dumps(_fmt(d), ensure_ascii=False)


# ---------------------------------------------------------------------- biblioteca
class LibraryInput(BaseModel):
    query: str = Field(description="Cosa cercare, con i termini tecnici (anche in inglese: molte fonti lo sono)")
    domain: str = Field(default="meccanica", description="Disciplina della biblioteca")


@tool(args_schema=LibraryInput)
async def library_search(query: str, domain: str = "meccanica") -> str:
    """Cerca nella biblioteca della disciplina (manuali aperti, Wikipedia, articoli arXiv, documenti dell'utente),
    aggiornata ogni settimana. Usala per definizioni, metodi, formule meno comuni e dati: poi cita [n]."""
    if _library is None:
        return "Biblioteca non disponibile (Qdrant spento o corpus non ancora creato): usa web_search."
    hits = await _library.search(domain, query, k=5)
    return format_passages(hits)


@tool
def library_status(domain: str = "meccanica") -> str:
    """Stato della biblioteca e del modello dell'esperto: testi, token, fonti, ultimo aggiornamento, se è ora
    di riaddestrare. Per domande tipo "quanto sai di meccanica?", "quando ti aggiorni?"."""
    st = read_status(_corpus_dir or "corpus", domain) if _corpus_dir else None
    if not st:
        return "Biblioteca mai aggiornata: va lanciato scripts/corpus_update.py (o il servizio 'corpus')."
    keep = {k: st.get(k) for k in ("nome", "aggiornato", "documenti", "token", "nuovi_token", "per_fonte",
                                   "ultimo_addestramento", "riaddestrare", "motivo")}
    return json.dumps(keep, ensure_ascii=False)


# ---------------------------------------------------------------------- travi
class LoadIn(BaseModel):
    kind: Literal["point", "uniform", "moment"] = Field(description="point = forza concentrata, uniform = "
                                                                     "distribuito, moment = coppia")
    value: float = Field(description="kN (point), kN/m (uniform), kN·m (moment, antiorario positivo). "
                                     "Carichi verso il basso positivi")
    a: float = Field(default=0.0, description="Posizione (inizio del distribuito) in m dall'estremo sinistro")
    b: float | None = Field(default=None, description="Fine del distribuito in m (vuoto = fino alla fine)")


class SectionIn(BaseModel):
    shape: Literal["rect", "circle", "tube", "rect_tube", "I", "T"]
    dims_mm: dict[str, float] = Field(description="rect {b,h} · circle {d} · tube {D,t} · rect_tube {B,H,t} · "
                                                  "I {h,b,tw,tf} · T {h,b,tw,tf}, in mm")


class BeamInput(BaseModel):
    support: Literal["appoggiata", "mensola"] = Field(description="appoggiata = appoggio e carrello agli estremi; "
                                                                   "mensola = incastro a sinistra, libera a destra")
    L_m: float = Field(description="Luce in metri")
    loads: list[LoadIn]
    material: str | None = Field(default=None, description="S235, S275, S355, AISI304, Al6061T6, C24, PLA, PETG…")
    E_GPa: float | None = Field(default=None, description="Modulo elastico se il materiale non è in tabella")
    section: SectionIn | None = None
    I_cm4: float | None = Field(default=None, description="Momento d'inerzia se noto (es. da tabella profili)")
    W_cm3: float | None = Field(default=None, description="Modulo di resistenza se noto")


@tool(args_schema=BeamInput)
def beam_calc(support: str, L_m: float, loads: list, material: str | None = None, E_GPa: float | None = None,
              section=None, I_cm4: float | None = None, W_cm3: float | None = None) -> str:
    """Trave isostatica: reazioni, taglio e momento massimi, freccia massima e, con sezione e materiale, tensione
    massima e sfruttamento rispetto allo snervamento. Carichi in kN, kN/m, kN·m; risultati in kN, kN·m, mm, MPa."""
    try:
        lds = []
        for ld in loads:
            d = ld.model_dump() if hasattr(ld, "model_dump") else dict(ld)
            lds.append(mech.Load(d["kind"], float(d["value"]) * 1000, float(d.get("a") or 0), d.get("b")))
        E = E_GPa * 1e9 if E_GPa else None
        mat = None
        if material:
            mat = mech.material(material)
            E = E or mat.get("E")
        sec = None
        I = I_cm4 * 1e-8 if I_cm4 else None
        W = W_cm3 * 1e-6 if W_cm3 else None
        if section is not None:
            s = section.model_dump() if hasattr(section, "model_dump") else dict(section)
            sec = mech.section_mm(s["shape"], **s["dims_mm"])
            I = I or sec.Ix * 1e-12
            W = W or sec.Wx * 1e-9
        r = mech.beam(support, L_m, lds, E, I)
    except (ValueError, KeyError) as e:
        return f"Errore nei dati: {e}"
    out = {
        "vincoli": r.support, "L_m": L_m,
        "reazioni": {k.replace("_N", "_kN").replace("_Nm", "_kNm"): v / 1000 for k, v in r.reactions.items()},
        "M_max_kNm": r.M_max / 1000, "x_M_max_m": r.x_M_max, "V_max_kN": r.V_max / 1000,
    }
    if r.deflection_max is not None:
        out |= {"freccia_max_mm": r.deflection_max * 1000, "x_freccia_m": r.x_deflection_max,
                "freccia_su_luce": f"L/{L_m / r.deflection_max:.0f}" if r.deflection_max else None}
    else:
        out["freccia"] = "serve E (materiale) e I (sezione) per la freccia"
    if sec is not None:
        out["sezione"] = sec.as_dict()
    if W:
        sigma = r.M_max / W
        out["sigma_max_MPa"] = sigma / 1e6
        if mat and mat.get("fy"):
            out["fy_MPa"] = mat["fy"] / 1e6
            out["sfruttamento_su_fy"] = sigma / mat["fy"]
            out["nota"] = ("Verifica elastica semplice (σ = M/W ≤ fy): per un progetto vero servono i coefficienti "
                           "di sicurezza della norma (es. EN 1993: γM0, combinazioni di carico) e le verifiche di "
                           "instabilità.")
    if mat:
        out["materiale"] = {"nome": mat["nome"], "fonte": mat["fonte"]}
    return _dump(out)


@tool(args_schema=SectionIn)
def section_properties(shape: str, dims_mm: dict) -> str:
    """Area, momenti d'inerzia, moduli di resistenza e raggi d'inerzia di una sezione (misure in mm)."""
    try:
        return _dump(mech.section_mm(shape, **dims_mm).as_dict())
    except (ValueError, KeyError, TypeError) as e:
        return f"Errore nei dati: {e} (servono: rect b,h · circle d · tube D,t · rect_tube B,H,t · I/T h,b,tw,tf)"


@tool
def material_properties(name: str) -> str:
    """Proprietà di un materiale in tabella (E, G, ν, fy, fu, densità, dilatazione termica) con la fonte.
    Disponibili: S235, S275, S355, AISI304, Al6061T6, C24, C25/30, PLA, PETG."""
    try:
        m = mech.material(name)
    except KeyError as e:
        return str(e)
    conv = {"E": ("E_GPa", 1e-9), "G": ("G_GPa", 1e-9), "fy": ("fy_MPa", 1e-6), "fu": ("fu_MPa", 1e-6),
            "fm_k": ("fm_k_MPa", 1e-6), "fck": ("fck_MPa", 1e-6), "rho": ("densita_kg_m3", 1),
            "alpha": ("alpha_1_su_K", 1)}
    out = {}
    for k, v in m.items():
        if k in conv and v is not None:
            out[conv[k][0]] = v * conv[k][1]
        else:
            out[k] = v
    return _dump(out)


FORMULAS = {
    "torsione_piena": (mech.torsion_solid, "T [N·m], d [m], L [m]?, G [Pa]?"),
    "torsione_cava": (mech.torsion_hollow, "T [N·m], D [m], d [m], L [m]?, G [Pa]?"),
    "coppia_da_potenza": (mech.shaft_power_torque, "P [W], rpm"),
    "eulero": (mech.euler_buckling, "E [Pa], I [m⁴], L [m], K (1, 2, 0.7, 0.5)"),
    "recipiente_cilindrico": (mech.thin_vessel, "p [Pa], r [m], t [m]"),
    "recipiente_sferico": (mech.thin_sphere, "p [Pa], r [m], t [m]"),
    "pressione_idrostatica": (mech.hydrostatic_pressure, "rho [kg/m³], h [m]"),
    "conduzione": (mech.conduction_heat_flow, "k [W/(m·K)], A [m²], dT [K], L [m]"),
    "dilatazione_termica": (mech.thermal_elongation, "alpha [1/K], L [m], dT [K]"),
    "tensione_termica_impedita": (mech.thermal_stress_restrained, "E [Pa], alpha [1/K], dT [K]"),
    "allungamento_assiale": (mech.axial_elongation, "F [N], L [m], E [Pa], A [m²]"),
    "von_mises": (mech.von_mises, "sx [Pa], sy [Pa], txy [Pa]"),
    "tensioni_principali": (mech.principal_stresses, "sx, sy, txy [Pa]"),
    "taglio_bulloni": (mech.bolt_shear_stress, "F [N], d [m], n_planes, n_bolts"),
    "molla_elicoidale": (mech.spring_rate_helical, "G [Pa], d [m], D [m], n"),
    "moto_parabolico": (mech.projectile, "v0 [m/s], angle_deg"),
    "rapporto_ingranaggi": (mech.gear_ratio_speed, "n_in [rpm], z_in, z_out"),
}


class FormulaInput(BaseModel):
    name: Literal[tuple(FORMULAS)]  # type: ignore[valid-type]
    params: dict[str, float] = Field(description="Parametri in unità SI, con i nomi indicati")


@tool(args_schema=FormulaInput)
def mech_formula(name: str, params: dict) -> str:
    """Formule classiche verificate, in unità SI: torsione_piena, torsione_cava, coppia_da_potenza, eulero,
    recipiente_cilindrico, recipiente_sferico, pressione_idrostatica, conduzione, dilatazione_termica,
    tensione_termica_impedita, allungamento_assiale, von_mises, tensioni_principali, taglio_bulloni,
    molla_elicoidale, moto_parabolico, rapporto_ingranaggi."""
    fn, sig = FORMULAS[name]
    try:
        res = fn(**params)
    except TypeError as e:
        return f"Parametri sbagliati per {name}: servono {sig} ({e})"
    except (ValueError, ZeroDivisionError) as e:
        return f"Errore nel calcolo: {e}"
    if isinstance(res, tuple):
        res = {"sigma1_Pa": res[0], "sigma2_Pa": res[1], "theta_p_rad": res[2]}
    return _dump({"formula": name, "parametri": params, "risultato": res})


class CalcInput(BaseModel):
    code: str = Field(description=(
        "Poche righe di calcolo Python con unità: es. 'F = 12*kN\\nA = pi*(20*mm)**2/4\\n(F/A).to(MPa)'. "
        "Unità: m mm cm N kN Pa kPa MPa GPa bar J kJ W kW Nm rpm deg rad K kg s, g0; Q_(valore, 'unità'). "
        "Simbolico: symbols, solve, Eq, diff, integrate. L'ultima riga è il risultato."))


@tool(args_schema=CalcInput)
async def calc(code: str) -> str:
    """Calcolatore con unità di misura e matematica simbolica, in un ambiente isolato. Per ogni conto che non è
    una delle formule pronte: niente numeri a memoria."""
    return json.dumps(await asyncio.to_thread(compute.run, code), ensure_ascii=False)


MECH_TOOLS = [beam_calc, section_properties, material_properties, mech_formula, calc, library_search,
              library_status]


def corpus_dir_exists(path: str | None) -> bool:
    return bool(path) and Path(path).exists()
