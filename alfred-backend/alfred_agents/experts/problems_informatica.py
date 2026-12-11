"""Esercizi di programmazione verificabili: si chiede una funzione Python, la verità sono i test (calcolati da
una soluzione di riferimento su dati casuali). Premio = tutti i test superati nella sandbox.

Le varianti (nomi, parametri, dati) cambiano a ogni esempio; le frasi riservate restano al banco di prova."""
from __future__ import annotations

import hashlib
import random
import textwrap

from .problems import Problem, _pick


def _asserts(fn: str, cases: list[tuple], ref) -> list[str]:
    out = []
    for args in cases:
        exp = ref(*args)
        call = ", ".join(repr(a) for a in args)
        out.append(f"assert {fn}({call}) == {exp!r}")
    return out


def rle(rng, lang, heldout):
    fn = rng.choice(["comprimi", "rle", "codifica_rle"])
    def ref(s):
        out, i = [], 0
        while i < len(s):
            j = i
            while j < len(s) and s[j] == s[i]:
                j += 1
            out.append(f"{s[i]}{j - i}")
            i = j
        return "".join(out)
    alpha = "ab" if rng.random() < 0.5 else "xyz"
    cases = [("",), ("a",)] + [("".join(rng.choice(alpha) * rng.randint(1, 4) for _ in range(rng.randint(2, 6))),)
                                for _ in range(5)]
    T = {"it": [f"Scrivi una funzione Python `{fn}(s)` che comprime una stringa con il run-length encoding: ogni "
                f"carattere seguito dal numero di ripetizioni consecutive (es. 'aaab' → 'a3b1'; stringa vuota → '').",
                f"Implementa `{fn}(s: str) -> str`: codifica run-length, carattere + conteggio per ogni gruppo di "
                f"caratteri uguali consecutivi ('aaab' diventa 'a3b1').",
                f"Mi serve `{fn}(s)` in Python: trasforma 'aaab' in 'a3b1' (lettera e quante volte si ripete di "
                f"seguito); '' resta ''."],
         "en": [f"Write a Python function `{fn}(s)` that run-length encodes a string: each character followed by "
                f"its consecutive count (e.g. 'aaab' → 'a3b1'; empty string → '').",
                f"Implement `{fn}(s: str) -> str` returning the run-length encoding ('aaab' → 'a3b1')."]}
    ref_code = textwrap.dedent(f'''
        def {fn}(s):
            out, i = [], 0
            while i < len(s):
                j = i
                while j < len(s) and s[j] == s[i]:
                    j += 1
                out.append(f"{{s[i]}}{{j - i}}")
                i = j
            return "".join(out)
        ''').strip()
    return T, _asserts(fn, cases, ref), ref_code, ["Scorro la stringa a gruppi di caratteri uguali (due indici), "
                                                   "O(n) in tempo."]


def merge_intervals(rng, lang, heldout):
    fn = rng.choice(["unisci_intervalli", "merge", "fondi"])
    def ref(iv):
        out = []
        for a, b in sorted(iv):
            if out and a <= out[-1][1]:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return out
    cases = [([],)]
    for _ in range(6):
        k = rng.randint(1, 7)
        iv = []
        for _ in range(k):
            a = rng.randint(0, 30)
            iv.append([a, a + rng.randint(0, 8)])
        cases.append((iv,))
    T = {"it": [f"Scrivi `{fn}(intervalli)` che riceve una lista di intervalli [inizio, fine] (non ordinati) e "
                f"restituisce la lista degli intervalli uniti dove si sovrappongono o si toccano, ordinata.",
                f"Implementa in Python `{fn}(iv)`: fonde gli intervalli chiusi sovrapposti (anche se si toccano agli "
                f"estremi) e li restituisce ordinati come liste [a, b].",
                f"Data una lista di coppie [a, b], `{fn}` deve restituire le coppie fuse e ordinate (gli intervalli "
                f"che condividono anche solo un punto si uniscono)."],
         "en": [f"Write `{fn}(intervals)` that takes a list of [start, end] intervals (unsorted) and returns the "
                f"merged list (overlapping or touching intervals merged), sorted, as [a, b] lists.",
                f"Implement `{fn}(iv)` merging closed intervals that overlap or touch; return sorted [a, b] lists."]}
    ref_code = textwrap.dedent(f'''
        def {fn}(iv):
            out = []
            for a, b in sorted(iv):
                if out and a <= out[-1][1]:
                    out[-1][1] = max(out[-1][1], b)
                else:
                    out.append([a, b])
            return out
        ''').strip()
    return T, _asserts(fn, cases, ref), ref_code, ["Ordino per inizio e unisco con l'ultimo intervallo aperto: "
                                                   "O(n log n)."]


def balanced(rng, lang, heldout):
    fn = rng.choice(["bilanciata", "parentesi_ok", "is_balanced"])
    pairs = {")": "(", "]": "[", "}": "{"}
    def ref(s):
        st = []
        for c in s:
            if c in "([{":
                st.append(c)
            elif c in pairs:
                if not st or st.pop() != pairs[c]:
                    return False
        return not st
    def gen_ok(d):
        if d == 0:
            return ""
        o, c = rng.choice([("(", ")"), ("[", "]"), ("{", "}")])
        return o + gen_ok(d - 1) + c + (gen_ok(rng.randint(0, d - 1)) if rng.random() < 0.5 else "")
    cases = [("",), ("x",)]
    for _ in range(6):
        s = gen_ok(rng.randint(1, 4))
        if rng.random() < 0.5 and s:
            i = rng.randrange(len(s))
            s = s[:i] + rng.choice(")]}([{") + s[i + 1:]
        cases.append((s.replace("", "a")[1:-1] if rng.random() < 0.3 else s,))
    T = {"it": [f"Scrivi `{fn}(s)` che dice (True/False) se le parentesi tonde, quadre e graffe di una stringa sono "
                f"bilanciate e ben annidate; gli altri caratteri si ignorano.",
                f"Funzione Python `{fn}(s) -> bool`: True se (), [] e {{}} si chiudono nell'ordine giusto, False "
                f"altrimenti (le lettere non contano).",
                f"Verifica con `{fn}` se una stringa ha parentesi di tre tipi correttamente bilanciate e annidate."],
         "en": [f"Write `{fn}(s)` returning True if the (), [] and {{}} brackets in a string are balanced and properly "
                f"nested; other characters are ignored.",
                f"Python `{fn}(s) -> bool`: True iff all three bracket types close in the right order."]}
    ref_code = textwrap.dedent(f'''
        def {fn}(s):
            pairs = {{")": "(", "]": "[", "}}": "{{"}}
            st = []
            for c in s:
                if c in "([{{":
                    st.append(c)
                elif c in pairs:
                    if not st or st.pop() != pairs[c]:
                        return False
            return not st
        ''').strip()
    return T, _asserts(fn, cases, ref), ref_code, ["Pila delle parentesi aperte: ogni chiusa deve corrispondere "
                                                   "all'ultima aperta. O(n)."]


def roman(rng, lang, heldout):
    fn = rng.choice(["da_romano", "roman_to_int", "romano"])
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    def to_rom(n):
        table = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
                 (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
        out = ""
        for v, s in table:
            while n >= v:
                out += s
                n -= v
        return out
    def ref(s):
        t = 0
        for i, c in enumerate(s):
            v = vals[c]
            t += -v if i + 1 < len(s) and vals[s[i + 1]] > v else v
        return t
    cases = [(to_rom(n),) for n in [1, 4, 9, 14, 40, 90, 400, 1994, 3999] + [rng.randint(1, 3999) for _ in range(3)]]
    T = {"it": [f"Scrivi `{fn}(s)` che converte un numero romano valido (1-3999) in intero.",
                f"Implementa `{fn}(s: str) -> int` per i numeri romani (es. 'MCMXCIV' → 1994).",
                f"Funzione `{fn}`: da numero romano a intero, con le sottrazioni (IV, IX, XL, XC, CD, CM)."],
         "en": [f"Write `{fn}(s)` converting a valid Roman numeral (1-3999) to an integer.",
                f"Implement `{fn}(s) -> int` for Roman numerals ('MCMXCIV' → 1994)."]}
    ref_code = textwrap.dedent(f'''
        def {fn}(s):
            vals = {{"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}}
            t = 0
            for i, c in enumerate(s):
                v = vals[c]
                t += -v if i + 1 < len(s) and vals[s[i + 1]] > v else v
            return t
        ''').strip()
    return T, _asserts(fn, cases, ref), ref_code, ["Sommo i valori; un simbolo minore prima di uno maggiore si "
                                                   "sottrae. O(n)."]


def islands(rng, lang, heldout):
    fn = rng.choice(["conta_isole", "num_islands", "isole"])
    def ref(g):
        g = [row[:] for row in g]
        R, C = len(g), len(g[0]) if g else 0
        n = 0
        for r in range(R):
            for c in range(C):
                if g[r][c] == 1:
                    n += 1
                    st = [(r, c)]
                    g[r][c] = 0
                    while st:
                        y, x = st.pop()
                        for yy, xx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                            if 0 <= yy < R and 0 <= xx < C and g[yy][xx] == 1:
                                g[yy][xx] = 0
                                st.append((yy, xx))
        return n
    cases = [([[0]],), ([[1]],)]
    for _ in range(5):
        R, C = rng.randint(2, 7), rng.randint(2, 7)
        cases.append(([[1 if rng.random() < 0.4 else 0 for _ in range(C)] for _ in range(R)],))
    T = {"it": [f"Scrivi `{fn}(griglia)`: data una matrice di 0 e 1, conta le isole (gruppi di 1 collegati in "
                f"orizzontale o verticale). Non modificare la griglia passata.",
                f"Implementa `{fn}(g)` che restituisce il numero di componenti connesse di 1 (4-vicinato) in una "
                f"lista di liste di 0/1, senza cambiare l'input.",
                f"Quante isole di 1 ci sono in una griglia? Scrivi `{fn}` (adiacenza solo su, giù, destra, sinistra)."],
         "en": [f"Write `{fn}(grid)`: given a matrix of 0s and 1s, count the islands (groups of 1s connected "
                f"horizontally or vertically). Do not modify the input.",
                f"Implement `{fn}(g)` returning the number of 4-connected components of 1s."]}
    ref_code = textwrap.dedent(f'''
        def {fn}(g):
            g = [row[:] for row in g]
            R, C = len(g), len(g[0]) if g else 0
            n = 0
            for r in range(R):
                for c in range(C):
                    if g[r][c] == 1:
                        n += 1
                        st = [(r, c)]
                        g[r][c] = 0
                        while st:
                            y, x = st.pop()
                            for yy, xx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                                if 0 <= yy < R and 0 <= xx < C and g[yy][xx] == 1:
                                    g[yy][xx] = 0
                                    st.append((yy, xx))
            return n
        ''').strip()
    return T, _asserts(fn, cases, ref) + [f"g = [[1, 0], [0, 1]]\n{fn}(g)\nassert g == [[1, 0], [0, 1]]"], ref_code, \
        ["Visita in profondità con una pila (niente ricorsione profonda) su una copia della griglia. O(R·C)."]


def lis(rng, lang, heldout):
    fn = rng.choice(["lis", "piu_lunga_crescente", "longest_increasing"])
    import bisect
    def ref(a):
        tails = []
        for x in a:
            i = bisect.bisect_left(tails, x)
            if i == len(tails):
                tails.append(x)
            else:
                tails[i] = x
        return len(tails)
    cases = [([],), ([5],)] + [([rng.randint(0, 20) for _ in range(rng.randint(3, 15))],) for _ in range(6)]
    cases.append((list(range(200, 0, -1)),))
    T = {"it": [f"Scrivi `{fn}(a)` che restituisce la lunghezza della più lunga sottosequenza strettamente crescente "
                f"di una lista di interi, in O(n log n).",
                f"Implementa `{fn}(a: list[int]) -> int`: lunghezza della LIS (strettamente crescente), efficiente.",
                f"Data una lista di interi, `{fn}` deve dire quanto è lunga la sottosequenza crescente (stretta) più "
                f"lunga; servono prestazioni O(n log n)."],
         "en": [f"Write `{fn}(a)` returning the length of the longest strictly increasing subsequence of a list of "
                f"integers, in O(n log n).",
                f"Implement `{fn}(a) -> int`: LIS length (strictly increasing), efficiently."]}
    ref_code = textwrap.dedent(f'''
        import bisect


        def {fn}(a):
            tails = []
            for x in a:
                i = bisect.bisect_left(tails, x)
                if i == len(tails):
                    tails.append(x)
                else:
                    tails[i] = x
            return len(tails)
        ''').strip()
    return T, _asserts(fn, cases, ref), ref_code, ["Patience sorting: per ogni lunghezza tengo la coda minima, "
                                                   "ricerca binaria. O(n log n)."]


def kv_parse(rng, lang, heldout):
    fn = rng.choice(["leggi_config", "parse_kv", "analizza"])
    sep = rng.choice([";", "&", ","])
    def ref(s):
        out = {}
        for part in s.split(sep):
            part = part.strip()
            if not part or "=" not in part:
                continue
            k, v = part.split("=", 1)
            k, v = k.strip(), v.strip()
            if v.lstrip("-").isdigit():
                v = int(v)
            out[k] = v
        return out
    keys = ["host", "porta", "debug", "utente", "timeout", "livello"]
    cases = [("",)]
    for _ in range(6):
        items = []
        for k in rng.sample(keys, rng.randint(1, 4)):
            v = rng.choice([str(rng.randint(-5, 9000)), rng.choice(["sì", "no", "abc", "x=y"])])
            items.append(f"{' ' * rng.randint(0, 1)}{k}={v}")
        if rng.random() < 0.4:
            items.append(" ")
        cases.append((sep.join(items),))
    T = {"it": [f"Scrivi `{fn}(s)` che legge una stringa di coppie 'chiave=valore' separate da '{sep}' e restituisce "
                f"un dizionario: spazi attorno tolti, valori interi convertiti in int (anche negativi), parti vuote o "
                f"senza '=' ignorate; se il valore contiene '=' si divide solo al primo.",
                f"Implementa il parser `{fn}(s)`: 'a=1{sep} b = x' → {{'a': 1, 'b': 'x'}}; numeri interi come int, "
                f"il resto come stringa, si divide al primo '=', parti vuote ignorate.",
                f"Funzione `{fn}`: da 'k=v{sep}k2=v2' a dizionario, con strip, interi convertiti, split al primo '=' e "
                f"segmenti vuoti o senza '=' saltati."],
         "en": [f"Write `{fn}(s)` parsing 'key=value' pairs separated by '{sep}' into a dict: strip spaces, convert "
                f"integer values (also negative) to int, ignore empty parts or parts without '='; split only at the "
                f"first '='.",
                f"Implement `{fn}(s)`: 'a=1{sep} b = x' → {{'a': 1, 'b': 'x'}} (ints converted, first '=' only)."]}
    ref_code = textwrap.dedent(f'''
        def {fn}(s):
            out = {{}}
            for part in s.split({sep!r}):
                part = part.strip()
                if not part or "=" not in part:
                    continue
                k, v = part.split("=", 1)
                k, v = k.strip(), v.strip()
                if v.lstrip("-").isdigit():
                    v = int(v)
                out[k] = v
            return out
        ''').strip()
    return T, _asserts(fn, cases, ref), ref_code, ["Split sul separatore, poi al primo '=', strip e conversione "
                                                   "degli interi."]


def lru(rng, lang, heldout):
    cls = rng.choice(["LRUCache", "CacheLRU", "Cache"])
    cap = rng.randint(2, 4)
    ops = []
    keys = list(range(1, 7))
    for _ in range(12):
        if rng.random() < 0.5:
            ops.append(("put", rng.choice(keys), rng.randint(0, 99)))
        else:
            ops.append(("get", rng.choice(keys)))
    from collections import OrderedDict
    d, results = OrderedDict(), []
    for op in ops:
        if op[0] == "put":
            d[op[1]] = op[2]
            d.move_to_end(op[1])
            if len(d) > cap:
                d.popitem(last=False)
        else:
            if op[1] in d:
                d.move_to_end(op[1])
                results.append(d[op[1]])
            else:
                results.append(-1)
    lines = [f"c = {cls}({cap})", "out = []"]
    for op in ops:
        lines.append(f"c.put({op[1]}, {op[2]})" if op[0] == "put" else f"out.append(c.get({op[1]}))")
    lines.append(f"assert out == {results!r}")
    tests = ["\n".join(lines), f"c = {cls}(1)\nc.put(1, 1)\nc.put(2, 2)\nassert c.get(1) == -1 and c.get(2) == 2"]
    T = {"it": [f"Scrivi una classe `{cls}(capacita)` con `get(chiave)` (valore o -1) e `put(chiave, valore)`: cache "
                f"LRU che, piena, scarta l'elemento usato meno di recente; get e put in O(1).",
                f"Implementa la cache `{cls}` (Least Recently Used) con capacità fissa: get restituisce -1 se manca e "
                f"rende l'elemento il più recente; put aggiorna o inserisce e, se serve, toglie il meno recente.",
                f"Mi serve `{cls}`: cache LRU con get/put O(1), -1 per le chiavi assenti, espulsione del meno usato "
                f"di recente."],
         "en": [f"Write a class `{cls}(capacity)` with `get(key)` (value or -1) and `put(key, value)`: an LRU cache "
                f"that evicts the least recently used item when full; O(1) operations.",
                f"Implement `{cls}`: LRU cache, get returns -1 if missing, O(1) get/put."]}
    ref_code = textwrap.dedent(f'''
        from collections import OrderedDict


        class {cls}:
            def __init__(self, capacita):
                self.cap = capacita
                self.d = OrderedDict()

            def get(self, k):
                if k not in self.d:
                    return -1
                self.d.move_to_end(k)
                return self.d[k]

            def put(self, k, v):
                self.d[k] = v
                self.d.move_to_end(k)
                if len(self.d) > self.cap:
                    self.d.popitem(last=False)
        ''').strip()
    return T, tests, ref_code, ["OrderedDict: move_to_end a ogni accesso, popitem(last=False) per espellere. O(1)."]


def anagrams(rng, lang, heldout):
    fn = rng.choice(["gruppi_anagrammi", "group_anagrams", "anagrammi"])
    def ref(words):
        g = {}
        for w in words:
            g.setdefault("".join(sorted(w)), []).append(w)
        return sorted(sorted(v) for v in g.values())
    base = ["roma", "amor", "mora", "ramo", "orma", "lago", "gola", "algo", "sale", "lesa", "elsa", "cane", "acne"]
    cases = [([],)] + [(rng.sample(base, rng.randint(2, 8)),) for _ in range(5)]
    T = {"it": [f"Scrivi `{fn}(parole)` che raggruppa le parole anagrammi tra loro: restituisce una lista di gruppi, "
                f"ogni gruppo ordinato alfabeticamente e i gruppi ordinati tra loro.",
                f"Implementa `{fn}(words)`: raggruppa gli anagrammi; output = lista ordinata di liste ordinate.",
                f"Con `{fn}`, data una lista di parole, ottieni i gruppi di anagrammi (ogni gruppo ordinato, e la "
                f"lista dei gruppi ordinata)."],
         "en": [f"Write `{fn}(words)` grouping words that are anagrams: return a sorted list of groups, each group "
                f"sorted alphabetically.",
                f"Implement `{fn}(words)`: anagram groups, as a sorted list of sorted lists."]}
    ref_code = textwrap.dedent(f'''
        def {fn}(words):
            g = {{}}
            for w in words:
                g.setdefault("".join(sorted(w)), []).append(w)
            return sorted(sorted(v) for v in g.values())
        ''').strip()
    return T, _asserts(fn, cases, ref), ref_code, ["Chiave = lettere ordinate; dizionario di liste. O(n·k log k)."]


def kth_prime(rng, lang, heldout):
    fn = rng.choice(["primo_n", "nth_prime", "ennesimo_primo"])
    def ref(n):
        c, k = 0, 1
        while c < n:
            k += 1
            if all(k % d for d in range(2, int(k ** 0.5) + 1)):
                c += 1
        return k
    cases = [(1,), (2,), (10,), (100,)] + [(rng.randint(3, 2000),) for _ in range(3)] + [(10000,)]
    T = {"it": [f"Scrivi `{fn}(n)` che restituisce l'n-esimo numero primo (n ≥ 1; il 1° è 2). Deve gestire n = 10000 "
                f"in meno di un secondo.",
                f"Implementa `{fn}(n) -> int`: n-esimo primo (1 → 2, 10 → 29), efficiente fino a n = 10000.",
                f"Con `{fn}(n)` calcola l'n-esimo primo; usa un crivello per essere veloce anche per n grandi."],
         "en": [f"Write `{fn}(n)` returning the n-th prime (n ≥ 1; the 1st is 2). It must handle n = 10000 in under "
                f"a second.",
                f"Implement `{fn}(n) -> int`: n-th prime (1 → 2, 10 → 29), efficient up to n = 10000."]}
    ref_code = textwrap.dedent(f'''
        import math


        def {fn}(n):
            limit = max(15, int(n * (math.log(n) + math.log(math.log(n)))) + 10) if n > 5 else 15
            sieve = bytearray([1]) * (limit + 1)
            sieve[0:2] = b"\\x00\\x00"
            for i in range(2, int(limit ** 0.5) + 1):
                if sieve[i]:
                    sieve[i * i::i] = bytearray(len(range(i * i, limit + 1, i)))
            count = 0
            for i, p in enumerate(sieve):
                if p:
                    count += 1
                    if count == n:
                        return i
        ''').strip()
    return T, _asserts(fn, cases, ref), ref_code, ["Crivello di Eratostene fino al limite p_n < n(ln n + ln ln n) "
                                                   "(n ≥ 6). O(N log log N)."]


FAMILIES = {f.__name__: f for f in (rle, merge_intervals, balanced, roman, islands, lis, kv_parse, lru, anagrams,
                                    kth_prime)}


def generate(n: int, seed: int = 0, heldout: bool = False, langs=("it", "en"), it_share: float = 0.6,
             families: list[str] | None = None) -> list[Problem]:
    rng = random.Random(seed)
    fams = [FAMILIES[f] for f in (families or list(FAMILIES))]
    out, seen, tries = [], set(), 0
    while len(out) < n and tries < n * 20:
        tries += 1
        f = fams[len(out) % len(fams)] if rng.random() < 0.5 else rng.choice(fams)
        lang = "it" if ("it" in langs and (len(langs) == 1 or rng.random() < it_share)) else "en"
        T, tests, ref_code, steps = f(rng, lang, heldout)
        q, ho = _pick(rng, T, lang, heldout)
        key = hashlib.sha1((q + "".join(tests)).encode()).hexdigest()[:12]
        if key in seen:
            continue
        seen.add(key)
        steps = [*steps, "Codice:\n```python\n" + ref_code + "\n```"]
        out.append(Problem(id=f"{f.__name__}-{key}", family=f.__name__, lang=lang, question=q, answer=float("nan"),
                           unit="", unit_label="", steps=steps, heldout=ho, kind="codice", tests=tests,
                           tools=[("code_run", {"code": ref_code, "tests": tests})], domain="informatica"))
    return out
