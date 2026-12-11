"""Strumenti dell'ingegnere biochimico: soluzioni, tamponi, cinetica, sequenze di DNA e proteine."""
from __future__ import annotations

from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from . import biochem
from .tools import _dump, calc, library_search, library_status


class BioFormulaInput(BaseModel):
    name: Literal[tuple(biochem.FORMULAS)]  # type: ignore[valid-type]
    params: dict = Field(description="Parametri con i nomi indicati (unità nel nome: _M, _mL, _cm, _C, …)")


@tool(args_schema=BioFormulaInput)
def bio_formula(name: str, params: dict) -> str:
    """Calcoli di laboratorio verificati: molar_mass (da formula, anche idrati), solution_mass (grammi da pesare),
    dilution (C1V1 = C2V2), buffer_ph e buffer_recipe (Henderson-Hasselbalch con i pKa dei tamponi comuni, Tris
    corretto per la temperatura), beer_lambert, michaelis_menten (anche con inibitori), fit_michaelis_menten (Km e
    Vmax dai dati), q10, doubling_time, rcf_rpm, dna_conc (ng/µL → nM), ligation (rapporto inserto:vettore)."""
    fn, sig = biochem.FORMULAS[name]
    try:
        res = fn(**params)
    except TypeError as e:
        return f"Parametri sbagliati per {name}: servono {sig} ({e})"
    except (ValueError, ZeroDivisionError, RuntimeError) as e:
        return f"Errore nel calcolo: {e}"
    return _dump({"formula": name, "parametri": params, "risultato": res})


class DnaInput(BaseModel):
    seq: str = Field(description="Sequenza di DNA o RNA (spazi e numeri vengono ignorati)")
    op: Literal["analizza", "primer", "traduci", "orf", "restrizione"] = "analizza"
    Na_mM: float = 50
    Mg_mM: float = 0
    dNTPs_mM: float = 0
    primer_nM: float = 250
    enzymes: list[str] | None = Field(default=None, description="Per 'restrizione': enzimi da cercare (vuoto = "
                                                                "quelli commerciali comuni)")


@tool(args_schema=DnaInput)
def dna_tools(seq: str, op: str = "analizza", Na_mM: float = 50, Mg_mM: float = 0, dNTPs_mM: float = 0,
              primer_nM: float = 250, enzymes: list[str] | None = None) -> str:
    """Sequenze di DNA: GC%, Tm (nearest-neighbor con sali e concentrazione del primer), complementare inversa,
    controllo dei primer (clamp, autocomplementarità, ripetizioni), traduzione, ORF, siti di restrizione."""
    try:
        return _dump(biochem.dna_tools(seq, op, Na_mM, Mg_mM, dNTPs_mM, primer_nM, enzymes))
    except (ValueError, KeyError) as e:
        return f"Errore: {e}"


@tool
def protein_tools(seq: str) -> str:
    """Proteine: massa (Da), punto isoelettrico, coefficiente di estinzione a 280 nm, GRAVY, indice di
    instabilità."""
    try:
        return _dump(biochem.protein_tools(seq))
    except ValueError as e:
        return f"Errore: {e}"


BIO_TOOLS = [bio_formula, dna_tools, protein_tools, calc, library_search, library_status]
