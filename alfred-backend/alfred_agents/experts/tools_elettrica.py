"""Strumenti dell'ingegnere elettrico: risolutore di circuiti (DC e AC), serie E, formule verificate."""
from __future__ import annotations

from typing import Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from . import elec
from .tools import _dump, calc, library_search, library_status


class CircuitInput(BaseModel):
    netlist: str = Field(description=(
        "Una riga per componente: 'R1 in out 10k', 'C1 out 0 100n', 'L1 a b 4.7u', 'V1 in 0 DC 5' (o 'AC 1', o "
        "'DC 5 AC 1'), 'I1 0 n1 DC 2m' (la corrente entra nel secondo nodo), 'E1 out 0 p n 100k' (tensione "
        "comandata: op-amp ideale). Massa = 0. Suffissi p n u m k M G."))
    analysis: Literal["dc", "ac"] = "dc"
    out_node: str | None = Field(default=None, description="AC: nodo di uscita")
    in_node: str | None = Field(default=None, description="AC: nodo di ingresso per il rapporto (vuoto = "
                                                          "generatore AC da 1 V)")
    f_start_Hz: float = 1.0
    f_stop_Hz: float = 1e6
    points: int = 80


@tool(args_schema=CircuitInput)
def circuit_solve(netlist: str, analysis: str = "dc", out_node: str | None = None, in_node: str | None = None,
                  f_start_Hz: float = 1.0, f_stop_Hz: float = 1e6, points: int = 80) -> str:
    """Risolve un circuito lineare con l'analisi nodale: in continua (tensioni dei nodi, corrente e potenza di ogni
    componente) o in frequenza (guadagno in dB, fase, frequenza a −3 dB). Usalo per partitori, filtri RC/LC/RLC,
    reti di polarizzazione, amplificatori con op-amp ideali, verifiche di correnti e potenze."""
    try:
        if analysis == "ac":
            if not out_node:
                return "Per l'analisi AC indica out_node."
            return _dump(elec.ac_report(netlist, out_node, f_start_Hz, f_stop_Hz, points, in_node))
        return _dump(elec.dc_report(netlist))
    except (ValueError, KeyError) as e:
        return f"Errore nella netlist: {e}"


class ElecFormulaInput(BaseModel):
    name: Literal[tuple(elec.FORMULAS)]  # type: ignore[valid-type]
    params: dict = Field(description="Parametri con i nomi indicati (unità nel nome: _mA, _A, _ohm, _F, _H, _Hz, "
                                     "_m, _mm2, _W)")


@tool(args_schema=ElecFormulaInput)
def elec_formula(name: str, params: dict) -> str:
    """Formule verificate: led_resistor (resistenza standard per un LED), divider (partitore con valori E24),
    cable_drop e cable_section (caduta di tensione e sezione minima dei cavi), battery_life, duty_average
    (corrente media di un dispositivo che dorme e si sveglia), linear_regulator (dissipazione e temperatura),
    buck (duty e induttanza), rc_cutoff, lc_resonance, power_ac (P, Q, S mono/trifase), mosfet_conduction,
    nearest_e (valore standard più vicino E6/E12/E24/E96)."""
    fn, sig = elec.FORMULAS[name]
    try:
        res = fn(**params)
    except TypeError as e:
        return f"Parametri sbagliati per {name}: servono {sig} ({e})"
    except (ValueError, ZeroDivisionError, KeyError) as e:
        return f"Errore nel calcolo: {e}"
    return _dump({"formula": name, "parametri": params, "risultato": res})


ELEC_TOOLS = [circuit_solve, elec_formula, calc, library_search, library_status]
