"""Verifica delle risposte numeriche: il "premio" dell'addestramento per rinforzo e il voto del banco di prova.

Il modello chiude la soluzione con una riga
    Risposta: 12,5 kN·m        (o "Answer: 12.5 kN*m")
Si prende l'ultima riga così, si legge il numero (virgola o punto decimale, migliaia con punto o spazio,
notazione scientifica 1,2e5 o 1,2×10^5) e l'unità; se l'unità è diversa da quella attesa ma compatibile si
converte con pint (kN·m ↔ N·m, mm ↔ m…). Giusto se l'errore relativo è entro la tolleranza.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache

ANSWER_LINE = re.compile(r"(?:^|\n)\s*\**\s*(?:Risposta|Answer|Risultato finale)\s*\**\s*[:=]\s*(.+)", re.I)
NUMBER = re.compile(
    r"(?P<sign>[-−–]?)\s*(?P<num>"
    r"\d{1,3}(?:[ \u202f]\d{3})+(?:,\d+)?(?!\d)"        # 12 500 · 1 234,5
    r"|\d{1,3}(?:\.\d{3})+,\d+"                         # 1.234,5
    r"|\d{1,3}(?:\.\d{3}){2,}(?!\d)"                   # 1.234.567
    r"|\d{1,3}(?:,\d{3})+\.\d+"                         # 1,234.5
    r"|\d{1,3}(?:,\d{3}){2,}(?!\d)"                     # 1,234,567
    r"|\d+(?:[.,]\d+)?)"                               # 12,5 · 12.5 · 1250
    r"\s*(?:(?:[eE](?P<exp1>[-+−]?\d+))|(?:\s*[×x·*]\s*10\s*\^?\s*(?P<exp2>[-+−]?\d+)))?")


@dataclass
class Parsed:
    value: float
    unit: str
    raw: str


@lru_cache(maxsize=1)
def _ureg():
    import pint
    return pint.UnitRegistry()


def _num(m: re.Match) -> float:
    s = m.group("num").replace(" ", "").replace(" ", "")
    if "," in s and "." in s:            # l'ultimo separatore è quello decimale
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif s.count(",") > 1:               # 1,234,567
        s = s.replace(",", "")
    elif "," in s:                       # una virgola sola: decimale (all'italiana)
        s = s.replace(",", ".")
    elif s.count(".") > 1:               # 1.234.567
        s = s.replace(".", "")
    v = float(s)
    exp = m.group("exp1") or m.group("exp2")
    if exp:
        v *= 10 ** int(exp.replace("−", "-"))
    if m.group("sign"):
        v = -v
    return v


def _clean_unit(u: str) -> str:
    u = u.strip().strip(".;)*").strip()
    u = u.replace("·", "*").replace("⋅", "*").replace("×", "*").replace("²", "**2").replace("³", "**3") \
        .replace("⁴", "**4").replace("µ", "u").replace("μ", "u").replace("°C", "degC").replace("°", "deg")
    u = re.sub(r"\s*\*\s*", "*", u)
    u = u.replace("Nm", "N*m") if re.fullmatch(r"k?Nm", u) else u
    return u.split(" ")[0] if " " in u and not u.startswith("(") else u


def parse_answer(text: str) -> Parsed | None:
    matches = list(ANSWER_LINE.finditer(text or ""))
    if not matches:
        return None
    line = matches[-1].group(1).strip().split("\n")[0]
    line = line.replace("$", "").replace("\\,", " ").replace("\\text{", "").replace("}", "")
    m = NUMBER.search(line)
    if not m:
        return None
    try:
        value = _num(m)
    except ValueError:
        return None
    unit = _clean_unit(line[m.end():])
    return Parsed(value, unit, line)


def to_unit(value: float, unit: str, target: str) -> float | None:
    """Converte value [unit] in target; None se non compatibili. Unità vuota = già nell'unità attesa."""
    if not unit or unit.lower() in ("", "-", "adim", "adimensionale") or not target:
        return value      # attesa senza unità (un conteggio, un rapporto): la parola dopo il numero non conta
    if unit == target:
        return value
    try:
        ureg = _ureg()
        q = ureg.Quantity(value, ureg.parse_units(unit) if not re.search(r"[*/]", unit) else ureg(unit).units)
        return float(q.to(ureg(target).units if re.search(r"[*/]", target) else ureg.parse_units(target)).magnitude)
    except Exception:  # noqa: BLE001 — unità sconosciuta o non compatibile
        return None


def check_answer(text: str, expected: float, unit: str, rel_tol: float = 0.015, abs_tol: float = 0.0) -> dict:
    """{"ok", "parsed", "value", "error"}: valore convertito nell'unità attesa ed errore relativo."""
    p = parse_answer(text)
    if p is None:
        return {"ok": False, "parsed": False, "value": None, "error": None}
    v = to_unit(p.value, p.unit, unit)
    if v is None:
        return {"ok": False, "parsed": True, "value": None, "error": None, "unit": p.unit}
    err = abs(v - expected) / abs(expected) if expected else abs(v)
    ok = math.isclose(v, expected, rel_tol=rel_tol, abs_tol=abs_tol)
    return {"ok": ok, "parsed": True, "value": v, "error": err}


def reward(text: str, expected: float, unit: str, rel_tol: float = 0.015) -> float:
    """Premio per il rinforzo: 1 giusto, 0.1 solo formato corretto, 0 senza risposta leggibile."""
    r = check_answer(text, expected, unit, rel_tol)
    if r["ok"]:
        return 1.0
    return 0.1 if r["parsed"] else 0.0
