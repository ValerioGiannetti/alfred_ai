"""Esecuzione isolata dei programmi candidati del motore di scoperta.

Il candidato è un programma Python scritto da un modello: definisce `solve()` (o la funzione del problema) che
ritorna una soluzione fatta di DATI (numeri, liste, dizionari). Il punteggio non lo calcola mai il candidato: lo
calcola il verificatore del problema, codice nostro, sui dati restituiti. Così un candidato non può "dichiararsi"
bravo.

Barriere:
1. analisi del codice: import solo da una lista bianca (math, numpy, itertools…), niente nomi o attributi che
   iniziano con "_", niente funzioni che leggono o scrivono file, eseguono codice o ispezionano l'interprete;
2. processo separato con `python -I`, senza le variabili d'ambiente del server, in una cartella temporanea, con
   limiti di CPU, memoria e dimensione dei file a ZERO (non può scrivere niente su disco).
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile

ALLOWED_MODULES = {"math", "numpy", "itertools", "functools", "random", "heapq", "collections", "statistics",
                   "fractions", "bisect", "cmath", "operator", "decimal", "dataclasses", "typing"}
FORBIDDEN_NAMES = {"eval", "exec", "compile", "open", "input", "breakpoint", "globals", "locals", "vars", "getattr",
                   "setattr", "delattr", "help", "exit", "quit", "memoryview", "__import__", "type", "object",
                   "super", "id", "dir", "classmethod", "staticmethod", "property", "os", "sys", "subprocess"}
# pezzi di nomi pericolosi ovunque compaiano, e nomi esatti (le funzioni di numpy che leggono o scrivono file)
FORBIDDEN_ATTR_PARTS = ("memmap", "ctypes", "tofile", "fromfile", "system", "popen", "environ", "socket", "pickle",
                        "builtins", "globals", "mro", "subclasses", "frame", "distutils", "f2py", "import", "exec")
FORBIDDEN_ATTRS = {"load", "save", "savez", "savez_compressed", "savetxt", "loadtxt", "genfromtxt", "fromregex",
                   "lib", "testing", "open", "gi_code", "cr_code", "ag_code", "fromstring", "frombuffer", "DataSource"}
MAX_CODE = 30_000


class UnsafeCode(ValueError):
    pass


# moduli in più per l'ingegnere informatico (esecuzione di codice con test): niente rete, file o processi
CODE_MODULES = ALLOWED_MODULES | {"re", "string", "json", "datetime", "time", "enum", "copy", "textwrap",
                                  "unicodedata", "array", "calendar", "uuid", "hashlib", "base64", "zoneinfo",
                                  "abc", "contextlib", "dataclasses", "numbers", "pprint", "graphlib", "secrets"}


def check(code: str, allowed: set[str] | None = None) -> None:
    allowed = allowed or ALLOWED_MODULES
    if len(code) > MAX_CODE:
        raise UnsafeCode("programma troppo lungo")
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise UnsafeCode(f"sintassi non valida alla riga {e.lineno}: {e.msg}") from None
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for n in names:
                if n.split(".")[0] not in allowed:
                    raise UnsafeCode(f"import non permesso: {n} (permessi: {', '.join(sorted(allowed))})")
            if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
                raise UnsafeCode("niente 'import *'")
        elif isinstance(node, (ast.Global, ast.Nonlocal, ast.AsyncFunctionDef, ast.Await, ast.AsyncWith,
                               ast.AsyncFor)):
            raise UnsafeCode(f"costrutto non permesso: {type(node).__name__}")
        elif isinstance(node, ast.Name) and (node.id.startswith("__") or node.id in FORBIDDEN_NAMES):
            raise UnsafeCode(f"nome non permesso: {node.id}")
        elif isinstance(node, ast.Attribute):
            a = node.attr.lower()
            # attributi "privati" solo sui propri oggetti (self._x): sui moduli porterebbero dentro l'interprete
            # (es. random._os)
            own = isinstance(node.value, ast.Name) and node.value.id in ("self", "cls")
            private = node.attr.startswith("__") or (node.attr.startswith("_") and not own)
            if private or node.attr in FORBIDDEN_ATTRS or any(p in a for p in FORBIDDEN_ATTR_PARTS):
                raise UnsafeCode(f"attributo non permesso: .{node.attr}")
        elif isinstance(node, ast.alias) and node.asname and node.asname.startswith("_"):
            raise UnsafeCode("alias non permesso")


_CHILD = r'''
import json, resource, sys, io, contextlib, builtins
cpu = int(sys.argv[1])
resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
resource.setrlimit(resource.RLIMIT_AS, (1536 << 20, 1536 << 20))
resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
entry = sys.argv[2]
allowed = set(sys.argv[3].split(","))
src = sys.stdin.read()
import math, itertools, functools, random, heapq, collections, statistics, fractions, bisect, cmath, operator
import decimal, dataclasses, typing
import numpy
for extra in allowed - set(__import__("sys").modules):
    try:
        __import__(extra)
    except ImportError:
        pass
real_import = builtins.__import__
def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level != 0 or name.split(".")[0] not in allowed:
        raise ImportError(f"import non permesso: {name}")
    return real_import(name, globals, locals, fromlist, level)
safe = {k: getattr(builtins, k) for k in (
    "abs all any bool dict divmod enumerate filter float frozenset hash int isinstance issubclass iter len list map "
    "max min next pow print range repr reversed round set slice sorted str sum tuple zip complex bytes chr ord "
    "bytearray callable format hex bin oct ascii NameError AttributeError LookupError UnicodeError "
    "ValueError TypeError ZeroDivisionError IndexError KeyError ArithmeticError Exception StopIteration "
    "RuntimeError NotImplementedError AssertionError OverflowError True False None").split()}
safe["__import__"] = guarded_import
safe["__build_class__"] = builtins.__build_class__
ns = {"__builtins__": safe, "__name__": "candidato"}
out = io.StringIO()
def conv(v, depth=0):
    if depth > 6:
        raise ValueError("risultato troppo annidato")
    if isinstance(v, (bool, int, float, str)) or v is None:
        if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
            raise ValueError("NaN o infinito nel risultato")
        return v
    if hasattr(v, "tolist"):
        return conv(v.tolist(), depth + 1)
    if hasattr(v, "item") and not hasattr(v, "__len__"):
        return conv(v.item(), depth + 1)
    if isinstance(v, dict):
        return {str(k): conv(x, depth + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [conv(x, depth + 1) for x in v]
    raise ValueError(f"tipo non serializzabile nel risultato: {type(v).__name__}")
try:
    with contextlib.redirect_stdout(out):
        exec(compile(src, "<candidato>", "exec"), ns)
        fn = ns.get(entry)
        if not callable(fn):
            raise ValueError(f"manca la funzione {entry}()")
        res = conv(fn())
    print(json.dumps({"ok": True, "result": res, "stdout": out.getvalue()[-800:]}))
except BaseException as e:
    import traceback
    tb = traceback.extract_tb(e.__traceback__)
    line = next((f.lineno for f in reversed(tb) if f.filename == "<candidato>"), None)
    print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"[:500], "line": line,
                      "stdout": out.getvalue()[-500:]}))
'''


def run(code: str, entry: str = "solve", timeout: float = 20, allowed: set[str] | None = None) -> dict:
    """{"ok": True, "result": ...} oppure {"ok": False, "error": ..., "line": ...}."""
    allowed = allowed or ALLOWED_MODULES
    try:
        check(code, allowed)
    except UnsafeCode as e:
        return {"ok": False, "error": str(e)}
    work = tempfile.mkdtemp(prefix="scoperta-")
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONHASHSEED": "0", "HOME": work, "OMP_NUM_THREADS": "1",
           "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    try:
        p = subprocess.run([sys.executable, "-I", "-c", _CHILD, str(int(timeout)), entry, ",".join(sorted(allowed))],
                           input=code, capture_output=True, text=True, timeout=timeout + 5, env=env, cwd=work)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"tempo scaduto ({timeout:.0f} s): troppo lento"}
    finally:
        try:
            os.rmdir(work)
        except OSError:
            pass
    if p.returncode < 0:
        return {"ok": False, "error": "interrotto: troppo tempo di CPU o troppa memoria"}
    try:
        return json.loads((p.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        err = (p.stderr or "").strip().splitlines()
        return {"ok": False, "error": (err[-1] if err else f"uscita {p.returncode}")[:400]}
