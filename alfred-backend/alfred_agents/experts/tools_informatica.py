"""Strumenti dell'ingegnere informatico: esecuzione di codice Python con test in una sandbox, SQL su un database
in memoria, misura della complessità. Il codice gira isolato (niente file, rete o processi)."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import textwrap
import time

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ..discovery import sandbox
from .tools import _dump, library_search, library_status


def _harness(code: str, tests: list[str]) -> str:
    """Il codice dell'utente + una funzione per test (ogni test è un blocco di istruzioni, di solito assert)."""
    parts = [code.rstrip(), ""]
    names = []
    for i, t in enumerate(tests[:40], 1):
        name = f"alfred_test_{i}"
        names.append(name)
        parts.append(f"def {name}():\n" + textwrap.indent(textwrap.dedent(t).strip() or "pass", "    ") + "\n")
    parts.append("def alfred_run_tests():\n    out = []\n"
                 f"    for i, fn in enumerate([{', '.join(names)}], 1):\n"
                 "        try:\n            fn()\n            out.append([i, 'ok', ''])\n"
                 "        except AssertionError as e:\n            out.append([i, 'fallito', repr(e)[:300]])\n"
                 "        except Exception as e:\n            out.append([i, 'errore', repr(e)[:300]])\n"
                 "    return out\n")
    return "\n".join(parts)


def run_with_tests(code: str, tests: list[str] | None = None, call: str | None = None,
                   timeout: float = 10) -> dict:
    if tests:
        res = sandbox.run(_harness(code, tests), "alfred_run_tests", timeout, sandbox.CODE_MODULES)
        if not res.get("ok"):
            return {"esito": "errore", "errore": res.get("error"), "riga": res.get("line"),
                    "output": res.get("stdout", "")}
        rows = res["result"]
        passed = sum(1 for r in rows if r[1] == "ok")
        return {"esito": "tutti superati" if passed == len(rows) else "alcuni test falliti",
                "superati": passed, "totali": len(rows),
                "dettagli": [{"test": r[0], "esito": r[1], **({"errore": r[2]} if r[2] else {})} for r in rows],
                "output": res.get("stdout", "")}
    entry_code = code if not call else code.rstrip() + f"\n\ndef alfred_entry():\n    return {call}\n"
    res = sandbox.run(entry_code, "alfred_entry" if call else "main", timeout, sandbox.CODE_MODULES)
    if not res.get("ok"):
        return {"esito": "errore", "errore": res.get("error"), "riga": res.get("line"), "output": res.get("stdout", "")}
    return {"esito": "ok", "risultato": res.get("result"), "output": res.get("stdout", "")}


class CodeInput(BaseModel):
    code: str = Field(description="Codice Python completo (funzioni, classi). Moduli permessi: math, re, json, "
                                  "itertools, collections, heapq, bisect, functools, datetime, time, dataclasses, "
                                  "typing, string, statistics, fractions, decimal, random, numpy…; niente file/rete")
    tests: list[str] = Field(default_factory=list, description="Test, uno per elemento: righe di assert, es. "
                                                               "'assert somma([1,2]) == 3'")
    call: str | None = Field(default=None, description="Senza test: un'espressione da valutare e restituire, es. "
                                                       "'parse(\"a=1\")'")


@tool(args_schema=CodeInput)
async def code_run(code: str, tests: list[str] | None = None, call: str | None = None) -> str:
    """Esegue codice Python in una sandbox e lancia i test (assert): dice quali passano e perché falliscono. Usalo
    SEMPRE prima di consegnare codice Python non banale: si consegna solo codice che passa i test."""
    if not tests and not call:
        return "Indica dei test (consigliato) o un'espressione `call` da valutare."
    return _dump(await asyncio.to_thread(run_with_tests, code, tests or [], call))


class ComplexityInput(BaseModel):
    code: str = Field(description="Codice con la funzione da misurare")
    setup: str = Field(description="Espressione che costruisce l'input di dimensione n, es. 'list(range(n))[::-1]'")
    call: str = Field(description="Chiamata da misurare usando `data`, es. 'ordina(data)'")
    sizes: list[int] = Field(default_factory=lambda: [1000, 2000, 4000, 8000, 16000])


@tool(args_schema=ComplexityInput)
async def code_complexity(code: str, setup: str, call: str, sizes: list[int] | None = None) -> str:
    """Misura i tempi della funzione su input crescenti e stima l'esponente della complessità (t ∝ n^k)."""
    sizes = [int(n) for n in (sizes or [1000, 2000, 4000, 8000, 16000])][:8]
    bench = (code.rstrip() + "\n\nimport time\n\ndef alfred_bench():\n    out = []\n"
             f"    for n in {sizes!r}:\n        data = {setup}\n        best = None\n"
             "        for _ in range(3):\n            t0 = time.perf_counter()\n"
             f"            {call}\n            dt = time.perf_counter() - t0\n"
             "            best = dt if best is None or dt < best else best\n"
             "        out.append([n, best])\n    return out\n")
    res = await asyncio.to_thread(sandbox.run, bench, "alfred_bench", 25, sandbox.CODE_MODULES)
    if not res.get("ok"):
        return _dump({"esito": "errore", "errore": res.get("error"), "riga": res.get("line")})
    import math
    pts = [(n, t) for n, t in res["result"] if t > 0]
    if len(pts) < 3:
        return _dump({"tempi_s": res["result"], "nota": "tempi troppo piccoli: usa dimensioni maggiori"})
    xs, ys = [math.log(n) for n, _ in pts], [math.log(t) for _, t in pts]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    k = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    guess = ("≈ O(log n) o costante" if k < 0.3 else "≈ O(n)" if k < 1.15 else "≈ O(n log n)" if k < 1.4 else
             "≈ O(n²)" if k < 2.3 else "≈ O(n³) o peggio")
    return _dump({"tempi_s": res["result"], "esponente_stimato": round(k, 2), "complessita": guess,
                  "nota": "misura empirica (rumore del server, cache): conferma con l'analisi dell'algoritmo"})


class SqlInput(BaseModel):
    ddl: str = Field(description="CREATE TABLE e INSERT per costruire i dati di prova")
    query: str = Field(description="Query da eseguire (anche più istruzioni separate da ;: si mostra l'ultima)")


def _sql(schema: str, query: str) -> dict:
    con = sqlite3.connect(":memory:")
    deny = {sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH}

    def auth(action, *_):
        return sqlite3.SQLITE_DENY if action in deny else sqlite3.SQLITE_OK
    con.set_authorizer(auth)
    start = time.monotonic()
    con.set_progress_handler(lambda: 1 if time.monotonic() - start > 5 else 0, 10_000)
    try:
        con.executescript(schema)
        stmts = [s for s in query.split(";") if s.strip()]
        for s in stmts[:-1]:
            con.execute(s)
        cur = con.execute(stmts[-1]) if stmts else None
        if cur is None or cur.description is None:
            return {"esito": "ok", "righe_modificate": con.total_changes}
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(51)
        plan = [r[-1] for r in con.execute("EXPLAIN QUERY PLAN " + stmts[-1]).fetchall()]
        return {"colonne": cols, "righe": [list(r) for r in rows[:50]], "altre_righe": len(rows) > 50,
                "piano": plan}
    except sqlite3.Error as e:
        return {"esito": "errore", "errore": str(e)}
    finally:
        con.close()


@tool(args_schema=SqlInput)
async def sql_run(ddl: str, query: str) -> str:
    """Esegue SQL (dialetto SQLite) su un database di prova in memoria: risultati e piano di esecuzione. Per
    verificare query, indici e join prima di proporli."""
    return json.dumps(await asyncio.to_thread(_sql, ddl, query), ensure_ascii=False, default=str)


INFO_TOOLS = [code_run, code_complexity, sql_run, library_search, library_status]
