"""Calcolatore sicuro per gli esperti: espressioni con unità di misura (pint) e matematica simbolica (sympy).

Il modello scrive poche righe di calcolo, per esempio:

    F = 12 * kN
    A = pi * (20 * mm)**2 / 4
    sigma = (F / A).to(MPa)

e riceve il risultato. Due barriere, perché il testo viene da un modello:
1. **analisi del codice** (AST): solo assegnazioni ed espressioni, niente import, niente attributi o nomi che
   iniziano con "_", solo funzioni di una lista bianca; potenze con esponenti enormi rifiutate;
2. **processo separato** con limite di tempo, CPU e memoria: anche un calcolo patologico non blocca il server.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys

TIMEOUT_S = 8
MAX_CODE = 4000
MAX_LINES = 60

# nomi che il codice può usare (definiti nel processo figlio, vedi _CHILD)
ALLOWED_NAMES = {
    # numeri e funzioni
    "pi", "e", "sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh", "exp", "log",
    "log10", "log2", "radians", "degrees", "hypot", "abs", "min", "max", "round", "sum", "len", "range", "float",
    "int", "pow", "ceil", "floor",
    # unità e grandezze
    "Q_", "ureg", "m", "mm", "cm", "km", "um", "s", "minute", "hour", "kg", "g_", "N", "kN", "MN", "Pa", "kPa",
    "MPa", "GPa", "bar", "J", "kJ", "MJ", "W", "kW", "MW", "Nm", "rpm", "deg", "rad", "K", "degC", "L_", "m3",
    "mm2", "mm3", "mm4", "m2", "m4", "Hz", "V", "A_", "ohm", "kWh", "g0",
    # simbolico
    "symbols", "Symbol", "solve", "Eq", "diff", "integrate", "simplify", "expand", "factor", "limit", "series",
    "nsolve", "Matrix", "Rational", "N_", "lambdify_", "oo",
    # costanti utili
    "True", "False", "None",
}
ALLOWED_ATTRS = {"to", "m_as", "magnitude", "units", "to_base_units", "to_compact", "subs", "evalf", "n", "T",
                 "inv", "det", "rhs", "lhs", "real", "imag", "free_symbols", "as_coefficients_dict"}
ALLOWED_NODES = (
    ast.Module, ast.Expr, ast.Assign, ast.AugAssign, ast.Name, ast.Load, ast.Store, ast.Constant, ast.BinOp,
    ast.UnaryOp, ast.Call, ast.keyword, ast.Attribute, ast.Tuple, ast.List, ast.Dict, ast.Subscript, ast.Slice,
    ast.Compare, ast.BoolOp, ast.IfExp, ast.ListComp, ast.comprehension,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd, ast.Not, ast.And,
    ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
)


class UnsafeCode(ValueError):
    pass


def check(code: str) -> None:
    """Solleva UnsafeCode se il codice esce dal recinto."""
    if len(code) > MAX_CODE or code.count("\n") > MAX_LINES:
        raise UnsafeCode("calcolo troppo lungo: dividilo in più chiamate")
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as e:
        raise UnsafeCode(f"sintassi non valida alla riga {e.lineno}: {e.msg}") from None
    assigned: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ALLOWED_NODES):
            raise UnsafeCode(f"costrutto non permesso: {type(node).__name__}")
        if isinstance(node, ast.Name):
            if node.id.startswith("_"):
                raise UnsafeCode(f"nome non permesso: {node.id}")
            if isinstance(node.ctx, ast.Store):
                assigned.add(node.id)
        if isinstance(node, ast.Attribute) and (node.attr.startswith("_") or node.attr not in ALLOWED_ATTRS):
            raise UnsafeCode(f"attributo non permesso: .{node.attr}")
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name) and f.id not in ALLOWED_NAMES:
                raise UnsafeCode(f"funzione non permessa: {f.id}")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            r = node.right
            if isinstance(r, ast.UnaryOp) and isinstance(r.operand, ast.Constant):
                r = r.operand
            if isinstance(r, ast.Constant) and isinstance(r.value, (int, float)) and abs(r.value) > 1000:
                raise UnsafeCode("esponente troppo grande")
            if isinstance(r, ast.BinOp) and isinstance(r.op, ast.Pow):
                raise UnsafeCode("potenze annidate non permesse")
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) > 200:
            raise UnsafeCode("stringa troppo lunga")
    for node in ast.walk(tree):     # i nomi letti devono essere permessi o assegnati prima
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id not in ALLOWED_NAMES and node.id not in assigned:
                raise UnsafeCode(f"nome sconosciuto: {node.id}")


_CHILD = r'''
import json, math, resource, sys
resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
resource.setrlimit(resource.RLIMIT_AS, (1024 * 1024 * 1024, 1024 * 1024 * 1024))
src = sys.stdin.read()
import pint, sympy as sp
ureg = pint.UnitRegistry()
Q_ = ureg.Quantity
ns = {"__builtins__": {}}
for k in ("sqrt sin cos tan asin acos atan atan2 sinh cosh tanh exp log log10 log2 radians degrees hypot ceil "
          "floor").split():
    ns[k] = getattr(math, k)
ns.update(pi=math.pi, e=math.e, abs=abs, min=min, max=max, round=round, sum=sum, len=len, range=range,
          float=float, int=int, pow=pow, True_=True)
u = ureg
ns.update(Q_=Q_, ureg=ureg, m=u.m, mm=u.mm, cm=u.cm, km=u.km, um=u.um, s=u.s, minute=u.minute, hour=u.hour,
          kg=u.kg, g_=u.g, N=u.N, kN=u.kN, MN=u.MN, Pa=u.Pa, kPa=u.kPa, MPa=u.MPa, GPa=u.GPa, bar=u.bar, J=u.J,
          kJ=u.kJ, MJ=u.MJ, W=u.W, kW=u.kW, MW=u.MW, Nm=u.N * u.m, rpm=u.rpm, deg=u.deg, rad=u.rad, K=u.K,
          degC=u.degC, L_=u.L, m3=u.m ** 3, mm2=u.mm ** 2, mm3=u.mm ** 3, mm4=u.mm ** 4, m2=u.m ** 2,
          m4=u.m ** 4, Hz=u.Hz, V=u.V, A_=u.A, ohm=u.ohm, kWh=u.kWh, g0=9.80665 * u.m / u.s ** 2)
ns.update(symbols=sp.symbols, Symbol=sp.Symbol, solve=sp.solve, Eq=sp.Eq, diff=sp.diff, integrate=sp.integrate,
          simplify=sp.simplify, expand=sp.expand, factor=sp.factor, limit=sp.limit, series=sp.series,
          nsolve=sp.nsolve, Matrix=sp.Matrix, Rational=sp.Rational, N_=sp.N, oo=sp.oo)
import ast
tree = ast.parse(src, mode="exec")
last = None
if tree.body and isinstance(tree.body[-1], ast.Expr):
    last = ast.Expression(tree.body.pop().value)
exec(compile(tree, "<calcolo>", "exec"), ns)
out = {}
def fmt(v):
    try:
        if hasattr(v, "magnitude") and hasattr(v, "units"):
            mag = v.magnitude
            return {"valore": float(mag) if not hasattr(mag, "__len__") else str(mag), "unita": f"{v.units:~P}"}
    except Exception:
        pass
    if isinstance(v, (int, float)):
        return v
    return str(v)
if last is not None:
    out["risultato"] = fmt(eval(compile(last, "<calcolo>", "eval"), ns))
skip = set(("Q_ ureg m mm cm km um s minute hour kg g_ N kN MN Pa kPa MPa GPa bar J kJ MJ W kW MW Nm rpm deg rad K "
            "degC L_ m3 mm2 mm3 mm4 m2 m4 Hz V A_ ohm kWh g0 pi e abs min max round sum len range float int pow "
            "True_ symbols Symbol solve Eq diff integrate simplify expand factor limit series nsolve Matrix Rational "
            "N_ oo sqrt sin cos tan asin acos atan atan2 sinh cosh tanh exp log log10 log2 radians degrees hypot "
            "ceil floor __builtins__").split())
out["variabili"] = {k: fmt(v) for k, v in ns.items() if k not in skip and not callable(v)}
print(json.dumps(out, ensure_ascii=False, default=str))
'''


def run(code: str, timeout: float = TIMEOUT_S) -> dict:
    """Esegue il calcolo in un processo separato. Ritorna {"risultato", "variabili"} o {"errore"}."""
    try:
        check(code)
    except UnsafeCode as e:
        return {"errore": str(e)}
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONHASHSEED": "0", "HOME": "/tmp"}
    try:
        p = subprocess.run([sys.executable, "-I", "-c", _CHILD], input=code, capture_output=True, text=True,
                           timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"errore": f"calcolo interrotto dopo {timeout:.0f} s"}
    if p.returncode < 0:
        return {"errore": "calcolo troppo pesante: interrotto (tempo o memoria)"}
    if p.returncode != 0:
        err = (p.stderr or "").strip().splitlines()
        last = err[-1] if err else f"uscita {p.returncode}"
        return {"errore": last[:400]}
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"errore": "risultato non leggibile"}
