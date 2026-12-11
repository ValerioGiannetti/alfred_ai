"""Motore CAD 3D dell'Officina: il modello scrive uno script build123d, qui lo si esegue in un processo isolato.

    L, W, T = 40, 22, 10.5                       # parametri in mm, in cima
    with BuildPart() as guscio:
        Box(L, W, T)
        fillet(guscio.edges().filter_by(Axis.Z), radius=6)
        offset(amount=-1.2, openings=guscio.faces().sort_by(Axis.Z)[-1])
    result = {"guscio": guscio}                  # Part, BuildPart, lista o dizionario nome → pezzo
    colors = {"guscio": "#2a2d31"}               # facoltativo

Escono: STEP (tutto l'assieme, per altri CAD), STL per pezzo (per lo slicer), proprietà (volume, ingombro,
baricentro, validità) e le interferenze tra i pezzi. I render e il GLB per l'app si fanno dopo, nel server
(render.py), dagli STL.

Tre barriere, perché lo script viene da un modello:
1. analisi del codice (AST): niente import, niente nomi o attributi che iniziano con "_", niente funzioni che
   leggono o scrivono file, niente percorsi nelle stringhe;
2. dallo spazio dei nomi di build123d si tolgono le funzioni che leggono o scrivono file (import_*, export_*…);
3. processo separato, senza le variabili d'ambiente del server, in una cartella temporanea, con limiti di tempo,
   CPU, memoria e dimensione dei file.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

TIMEOUT_S = 90
MAX_CODE = 20_000
MAX_LINES = 400
MAX_PARTS = 12

FORBIDDEN_NAMES = {"eval", "exec", "compile", "open", "input", "breakpoint", "globals", "locals", "vars", "getattr",
                   "setattr", "delattr", "help", "exit", "quit", "memoryview", "type", "object", "super", "id",
                   "dir", "classmethod", "staticmethod", "property", "bytearray", "bytes", "chr", "ord", "os", "sys",
                   "Path", "Mesher", "ExportDXF", "ExportSVG", "Drawing", "Importer"}
# pezzi di nomi di attributi che portano a file, processi o all'interno di Python
FORBIDDEN_ATTR_PARTS = ("export", "import", "read", "write", "save", "load", "file", "path", "open", "system",
                        "popen", "spawn", "environ", "socket", "subprocess", "pickle", "builtins", "globals",
                        "mro", "subclasses", "code", "frame", "dump")
ALLOWED_NODES = (
    ast.Module, ast.Expr, ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Name, ast.Load, ast.Store, ast.Del,
    ast.Constant, ast.BinOp, ast.UnaryOp, ast.Call, ast.keyword, ast.Attribute, ast.Tuple, ast.List, ast.Dict,
    ast.Set, ast.Subscript, ast.Slice, ast.Compare, ast.BoolOp, ast.IfExp, ast.ListComp, ast.DictComp,
    ast.SetComp, ast.GeneratorExp, ast.comprehension, ast.Starred, ast.JoinedStr, ast.FormattedValue,
    ast.With, ast.withitem, ast.For, ast.While, ast.If, ast.Break, ast.Continue, ast.Pass, ast.FunctionDef,
    ast.arguments, ast.arg, ast.Return, ast.Lambda, ast.Assert, ast.Delete,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd, ast.Not, ast.And,
    ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot,
    ast.MatMult, ast.BitAnd, ast.BitOr, ast.BitXor, ast.Invert, ast.LShift, ast.RShift,
)


class UnsafeCode(ValueError):
    pass


def check(code: str) -> None:
    if len(code) > MAX_CODE or code.count("\n") > MAX_LINES:
        raise UnsafeCode(f"script troppo lungo (massimo {MAX_LINES} righe)")
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as e:
        raise UnsafeCode(f"sintassi non valida alla riga {e.lineno}: {e.msg}") from None
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            raise UnsafeCode("niente import: build123d e math sono già disponibili")
        if not isinstance(node, ALLOWED_NODES):
            raise UnsafeCode(f"costrutto non permesso: {type(node).__name__}")
        if isinstance(node, ast.FunctionDef) and node.decorator_list:
            raise UnsafeCode("decoratori non permessi")
        if isinstance(node, ast.Name):
            if node.id.startswith("_") or node.id in FORBIDDEN_NAMES:
                raise UnsafeCode(f"nome non permesso: {node.id}")
        if isinstance(node, ast.Attribute):
            a = node.attr.lower()
            if node.attr.startswith("_") or any(p in a for p in FORBIDDEN_ATTR_PARTS):
                raise UnsafeCode(f"attributo non permesso: .{node.attr}")
        if isinstance(node, ast.keyword) and node.arg and (node.arg.startswith("_") or "path" in node.arg.lower()):
            raise UnsafeCode(f"parametro non permesso: {node.arg}")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "/" in node.value or "\\" in node.value or len(node.value) > 300:
                raise UnsafeCode("stringhe con percorsi (/ o \\) non permesse")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            r = node.right.operand if isinstance(node.right, ast.UnaryOp) else node.right
            if isinstance(r, ast.Constant) and isinstance(r.value, (int, float)) and abs(r.value) > 100:
                raise UnsafeCode("esponente troppo grande")


_CHILD = r'''
import io, json, math, resource, sys, contextlib
resource.setrlimit(resource.RLIMIT_CPU, (75, 75))
resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
resource.setrlimit(resource.RLIMIT_FSIZE, (200 << 20, 200 << 20))
src = sys.stdin.read()
outdir = sys.argv[1]
import build123d as bd
ns = {k: getattr(bd, k) for k in dir(bd) if not k.startswith("_")}
for k in list(ns):
    kl = k.lower()
    if kl.startswith(("import", "export")) or k in ("Mesher", "ExportDXF", "ExportSVG", "Drawing") or "path" == kl:
        ns.pop(k)
safe_builtins = {k: __builtins__[k] if isinstance(__builtins__, dict) else getattr(__builtins__, k) for k in (
    "abs min max round sum len range enumerate zip list tuple dict set frozenset sorted reversed float int bool str "
    "print isinstance map filter any all divmod pow hasattr ValueError Exception RuntimeError True False None "
    "slice iter next").split()}
ns["__builtins__"] = safe_builtins
ns["math"] = math
for k in ("pi", "sqrt", "sin", "cos", "tan", "atan2", "radians", "degrees", "hypot", "ceil", "floor"):
    ns.setdefault(k, getattr(math, k))
buf = io.StringIO()
try:
    with contextlib.redirect_stdout(buf):
        exec(compile(src, "<cad>", "exec"), ns)
except Exception as e:
    import traceback
    tb = traceback.extract_tb(e.__traceback__)
    line = next((f.lineno for f in reversed(tb) if f.filename == "<cad>"), None)
    print(json.dumps({"errore": f"{type(e).__name__}: {e}"[:600], "riga": line, "output": buf.getvalue()[-1500:]}))
    sys.exit(0)

res = ns.get("result")
if res is None:
    print(json.dumps({"errore": "lo script deve assegnare il risultato a `result` (pezzo, lista o dizionario)"}))
    sys.exit(0)
colors = ns.get("colors") if isinstance(ns.get("colors"), dict) else {}

def as_part(v):
    if isinstance(v, (bd.BuildPart,)):
        return v.part
    if hasattr(v, "part") and not isinstance(v, bd.Shape):
        return v.part
    return v

if isinstance(res, dict):
    items = list(res.items())
elif isinstance(res, (list, tuple)):
    items = [(f"pezzo{i + 1}", v) for i, v in enumerate(res)]
else:
    items = [("pezzo", res)]
parts = []
for name, v in items[:''' + str(MAX_PARTS) + r''']:
    p = as_part(v)
    if not isinstance(p, bd.Shape) or p.volume <= 0:
        print(json.dumps({"errore": f"'{name}' non è un solido (volume nullo o tipo {type(p).__name__})"}))
        sys.exit(0)
    parts.append((str(name)[:40], p))

info = {"pezzi": [], "interferenze": [], "output": buf.getvalue()[-1500:]}
for name, p in parts:
    bb = p.bounding_box()
    try:
        com = p.center(bd.CenterOf.MASS)
    except Exception:
        com = bb.center()
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in name) or "pezzo"
    bd.export_stl(p, f"{outdir}/{safe}.stl", tolerance=0.05, angular_tolerance=0.2)
    info["pezzi"].append({
        "nome": name, "file": safe, "colore": colors.get(name),
        "volume_mm3": round(p.volume, 2), "area_mm2": round(p.area, 1),
        "ingombro_mm": [round(bb.size.X, 2), round(bb.size.Y, 2), round(bb.size.Z, 2)],
        "min_mm": [round(bb.min.X, 2), round(bb.min.Y, 2), round(bb.min.Z, 2)],
        "baricentro_mm": [round(com.X, 2), round(com.Y, 2), round(com.Z, 2)],
        "valido": bool(p.is_valid), "solidi": len(p.solids()), "facce": len(p.faces()),
    })
for i in range(len(parts)):
    for j in range(i + 1, len(parts)):
        a, b = parts[i][1], parts[j][1]
        if not a.bounding_box().overlaps(b.bounding_box()):
            continue
        try:
            v = (a & b).volume
        except Exception:
            v = 0.0
        if v > 0.01:
            info["interferenze"].append({"pezzi": [parts[i][0], parts[j][0]], "volume_mm3": round(v, 2)})
asm = bd.Compound(children=[p for _, p in parts]) if len(parts) > 1 else parts[0][1]
bd.export_step(asm, f"{outdir}/assieme.step")
print(json.dumps(info))
'''


def run(code: str, outdir: str | Path, timeout: float = TIMEOUT_S) -> dict:
    """Esegue lo script in un processo isolato e scrive STEP e STL in outdir. Ritorna le proprietà o {"errore"}."""
    try:
        check(code)
    except UnsafeCode as e:
        return {"errore": str(e)}
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONHASHSEED": "0", "HOME": str(outdir), "TMPDIR": str(outdir),
           "OMP_NUM_THREADS": "2"}
    try:
        p = subprocess.run([sys.executable, "-I", "-c", _CHILD, str(outdir)], input=code, capture_output=True,
                           text=True, timeout=timeout, env=env, cwd=str(outdir))
    except subprocess.TimeoutExpired:
        return {"errore": f"modello troppo lento da calcolare: interrotto dopo {timeout:.0f} s (meno dettagli, "
                          f"meno raccordi o pezzi più semplici)"}
    if p.returncode < 0:
        return {"errore": "modello troppo pesante: interrotto (tempo o memoria)"}
    lines = (p.stdout or "").strip().splitlines()
    try:
        return json.loads(lines[-1])
    except (ValueError, IndexError):
        err = (p.stderr or "").strip().splitlines()
        return {"errore": (err[-1] if err else f"uscita {p.returncode}")[:500]}


def new_workdir() -> Path:
    return Path(tempfile.mkdtemp(prefix="cad-"))
