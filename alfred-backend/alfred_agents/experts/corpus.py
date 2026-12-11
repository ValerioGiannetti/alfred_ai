"""Il corpus degli esperti: i testi di ogni disciplina, puliti, senza doppioni, con licenza e provenienza.

Sta in un SQLite a parte (CORPUS_DIR/corpus.db), perché può crescere a decine di GB e non deve rallentare il
database di Alfred. Ogni testo ha:
- `id` stabile per fonte (es. "wiki:it:12345", "arxiv:2501.01234"): se la fonte cambia il testo, il documento
  si aggiorna e torna da indicizzare;
- `sha` del testo normalizzato e `simhash` per scartare copie e quasi-copie;
- `indexed` (già nella biblioteca di ricerca) e `trained_run` (già usato in un addestramento): così si sa quanto
  testo nuovo c'è dall'ultimo addestramento.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

MIN_CHARS = 400
MAX_CHARS = 400_000
CHARS_PER_TOKEN = 4.0          # stima: ~4 caratteri per token (inglese), un po' meno in italiano
SIMHASH_BITS = 64
NEAR_DUP_DISTANCE = 6          # su 64 bit: testi diversi stanno intorno a 32

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
  id TEXT PRIMARY KEY, domain TEXT NOT NULL, source TEXT NOT NULL, url TEXT, title TEXT, license TEXT,
  lang TEXT, text TEXT NOT NULL, sha TEXT NOT NULL, simhash INTEGER NOT NULL, tokens INTEGER NOT NULL,
  version TEXT, added INTEGER NOT NULL, updated INTEGER NOT NULL, indexed INTEGER NOT NULL DEFAULT 0,
  trained_run TEXT);
CREATE INDEX IF NOT EXISTS docs_domain ON docs(domain, indexed);
CREATE INDEX IF NOT EXISTS docs_sha ON docs(domain, sha);
CREATE TABLE IF NOT EXISTS runs (
  domain TEXT NOT NULL, source TEXT NOT NULL, last_run INTEGER NOT NULL, cursor TEXT,
  PRIMARY KEY (domain, source));
CREATE TABLE IF NOT EXISTS trainings (
  run TEXT PRIMARY KEY, domain TEXT NOT NULL, started INTEGER NOT NULL, tokens INTEGER NOT NULL, notes TEXT);
"""


@dataclass
class Doc:
    id: str
    source: str
    text: str
    title: str = ""
    url: str = ""
    license: str = ""
    lang: str = ""
    version: str = ""                         # revisione della fonte (es. revid di Wikipedia, commit OpenStax)
    meta: dict = field(default_factory=dict)


# ---------------------------------------------------------------------- pulizia e filtri
_WS = re.compile(r"[ \t ]+")
_MANY_NL = re.compile(r"\n{3,}")
_IT = set("il lo la gli le di del della che per con non una sono nel nella anche come più questo questa tra si "
          "dei delle alla alle".split())
_EN = set("the of and to in is that for with as are this be by on from which an at or it can these was".split())


def clean_text(text: str) -> str:
    """Spazi, a capo e caratteri di controllo; righe ripetute (intestazioni e piè di pagina dei PDF) tolte."""
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(ch for ch in text if ch == "\n" or ch == "\t" or unicodedata.category(ch)[0] != "C")
    lines = [_WS.sub(" ", ln).strip() for ln in text.split("\n")]
    counts: dict[str, int] = {}
    for ln in lines:
        if 3 <= len(ln) <= 80:
            counts[ln] = counts.get(ln, 0) + 1
    repeated = {ln for ln, c in counts.items() if c >= 4 and not ln.startswith(("=", "#"))}
    lines = [ln for ln in lines if ln not in repeated and not re.fullmatch(r"\d{1,4}", ln)]
    out = _MANY_NL.sub("\n\n", "\n".join(lines)).strip()
    # parole spezzate a fine riga nei PDF: "defor-\nmazione" → "deformazione"
    return re.sub(r"(\w)-\n(\w)", r"\1\2", out)


def detect_lang(text: str) -> str:
    words = re.findall(r"[a-zàèéìòù]+", text[:20_000].lower())
    it = sum(w in _IT for w in words)
    en = sum(w in _EN for w in words)
    if it + en < 10:
        return ""
    return "it" if it > en else "en"


def quality(text: str) -> str | None:
    """None se il testo va bene, altrimenti il motivo dello scarto."""
    if len(text) < MIN_CHARS:
        return "troppo corto"
    letters = sum(ch.isalpha() for ch in text)
    if letters / max(1, len(text)) < 0.45:
        return "troppi simboli (tabelle o testo rotto)"
    words = text.split()
    if len(words) < 60:
        return "poche parole"
    if sum(len(w) for w in words) / len(words) > 14:
        return "parole troppo lunghe (testo estratto male)"
    if detect_lang(text) not in ("it", "en"):
        return "lingua non riconosciuta (solo italiano e inglese)"
    return None


def normalize_for_hash(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z0-9]+", t))


def sha(text: str) -> str:
    return hashlib.sha1(normalize_for_hash(text).encode()).hexdigest()


def simhash(text: str) -> int:
    """SimHash a 64 bit su gruppi di 5 parole: testi quasi uguali hanno pochi bit diversi."""
    words = normalize_for_hash(text).split()
    if len(words) < 5:
        words = words + [""] * (5 - len(words))
    v = [0] * SIMHASH_BITS
    step = max(1, (len(words) - 4) // 4000)          # testi lunghissimi: un campione di 4000 gruppi
    for i in range(0, len(words) - 4, step):
        h = int.from_bytes(hashlib.blake2b(" ".join(words[i:i + 5]).encode(), digest_size=8).digest(), "big")
        for b in range(SIMHASH_BITS):
            v[b] += 1 if h >> b & 1 else -1
    out = 0
    for b in range(SIMHASH_BITS):
        if v[b] > 0:
            out |= 1 << b
    return out - (1 << 63)          # SQLite: interi con segno


def hamming(a: int, b: int) -> int:
    return bin((a ^ b) & ((1 << 64) - 1)).count("1")


def estimate_tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN)


def chunks(text: str, size: int = 1200, overlap: int = 150) -> list[str]:
    """Pezzi per la biblioteca di ricerca: per paragrafi, ~1200 caratteri, con un po' di sovrapposizione."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out: list[str] = []
    cur = ""
    for p in paras:
        while len(p) > size:                      # paragrafo enorme: si taglia sulle frasi
            cut = p.rfind(". ", 0, size)
            cut = cut + 1 if cut > size // 2 else size
            if cur:
                out.append(cur)
                cur = ""
            out.append(p[:cut].strip())
            p = p[max(0, cut - overlap):].strip()
        if len(cur) + len(p) + 2 > size and cur:
            out.append(cur)
            cur = cur[-overlap:] + "\n\n" + p if overlap else p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        out.append(cur)
    return [c for c in out if len(c) >= 80]


# ---------------------------------------------------------------------- archivio
class CorpusStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "corpus.db", check_same_thread=False)   # usato anche da asyncio.to_thread
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def domain_dir(self, domain: str) -> Path:
        d = self.root / domain
        (d / "miei").mkdir(parents=True, exist_ok=True)
        return d

    # --- documenti
    def upsert(self, domain: str, doc: Doc) -> str:
        """Aggiunge o aggiorna un testo. Ritorna: new, updated, same, duplicate o "scartato: <motivo>"."""
        text = clean_text(doc.text)[:MAX_CHARS]
        reason = quality(text)
        if reason:
            return f"scartato: {reason}"
        h = sha(text)
        old = self.db.execute("SELECT sha FROM docs WHERE id=?", (doc.id,)).fetchone()
        if old and old["sha"] == h:
            return "same"
        if self.db.execute("SELECT 1 FROM docs WHERE domain=? AND sha=? AND id<>?", (domain, h, doc.id)).fetchone():
            return "duplicate"
        sh = simhash(text)
        for row in self.db.execute("SELECT id, simhash FROM docs WHERE domain=? AND id<>? AND tokens BETWEEN ? AND ?",
                                   (domain, doc.id, int(estimate_tokens(text) * 0.8),
                                    int(estimate_tokens(text) * 1.25) + 1)):
            if hamming(row["simhash"], sh) <= NEAR_DUP_DISTANCE:
                return "duplicate"
        now = int(time.time())
        lang = doc.lang or detect_lang(text)
        if old:
            self.db.execute(
                "UPDATE docs SET text=?, sha=?, simhash=?, tokens=?, title=?, url=?, license=?, lang=?, version=?, "
                "updated=?, indexed=0, trained_run=NULL WHERE id=?",
                (text, h, sh, estimate_tokens(text), doc.title, doc.url, doc.license, lang, doc.version, now, doc.id))
            status = "updated"
        else:
            self.db.execute(
                "INSERT INTO docs(id, domain, source, url, title, license, lang, text, sha, simhash, tokens, "
                "version, added, updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (doc.id, domain, doc.source, doc.url, doc.title, doc.license, lang, text, h, sh,
                 estimate_tokens(text), doc.version, now, now))
            status = "new"
        self.db.commit()
        return status

    def version(self, doc_id: str) -> str | None:
        row = self.db.execute("SELECT version FROM docs WHERE id=?", (doc_id,)).fetchone()
        return row["version"] if row else None

    def remove(self, doc_id: str) -> None:
        self.db.execute("DELETE FROM docs WHERE id=?", (doc_id,))
        self.db.commit()

    def pending_index(self, domain: str, limit: int = 200) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM docs WHERE domain=? AND indexed=0 LIMIT ?", (domain, limit)).fetchall()

    def mark_indexed(self, ids: list[str]) -> None:
        self.db.executemany("UPDATE docs SET indexed=1 WHERE id=?", [(i,) for i in ids])
        self.db.commit()

    def iter_docs(self, domain: str, only_untrained: bool = False):
        q = "SELECT * FROM docs WHERE domain=?" + (" AND trained_run IS NULL" if only_untrained else "")
        yield from self.db.execute(q + " ORDER BY added", (domain,))

    # --- esecuzioni delle fonti (per riprendere da dove si era rimasti)
    def last_run(self, domain: str, source: str) -> tuple[int, str | None]:
        row = self.db.execute("SELECT last_run, cursor FROM runs WHERE domain=? AND source=?",
                              (domain, source)).fetchone()
        return (row["last_run"], row["cursor"]) if row else (0, None)

    def set_run(self, domain: str, source: str, when: int, cursor: str | None = None) -> None:
        self.db.execute("INSERT INTO runs(domain, source, last_run, cursor) VALUES (?,?,?,?) "
                        "ON CONFLICT(domain, source) DO UPDATE SET last_run=excluded.last_run, cursor=excluded.cursor",
                        (domain, source, when, cursor))
        self.db.commit()

    # --- addestramenti
    def mark_trained(self, domain: str, run: str, doc_ids: list[str], notes: str = "") -> int:
        tokens = 0
        for i in range(0, len(doc_ids), 500):
            part = doc_ids[i:i + 500]
            self.db.execute(f"UPDATE docs SET trained_run=? WHERE id IN ({','.join('?' * len(part))})", (run, *part))
            tokens += self.db.execute(f"SELECT COALESCE(SUM(tokens),0) FROM docs WHERE id IN "
                                      f"({','.join('?' * len(part))})", part).fetchone()[0]
        self.db.execute("INSERT OR REPLACE INTO trainings(run, domain, started, tokens, notes) VALUES (?,?,?,?,?)",
                        (run, domain, int(time.time()), tokens, notes))
        self.db.commit()
        return tokens

    def stats(self, domain: str) -> dict:
        tot = self.db.execute("SELECT COUNT(*) n, COALESCE(SUM(tokens),0) t FROM docs WHERE domain=?",
                              (domain,)).fetchone()
        new = self.db.execute("SELECT COUNT(*) n, COALESCE(SUM(tokens),0) t FROM docs WHERE domain=? "
                              "AND trained_run IS NULL", (domain,)).fetchone()
        by_source = {r["source"]: {"documenti": r["n"], "token": r["t"]} for r in self.db.execute(
            "SELECT source, COUNT(*) n, COALESCE(SUM(tokens),0) t FROM docs WHERE domain=? GROUP BY source",
            (domain,))}
        pend = self.db.execute("SELECT COUNT(*) n FROM docs WHERE domain=? AND indexed=0", (domain,)).fetchone()
        last = self.db.execute("SELECT run, started, tokens FROM trainings WHERE domain=? ORDER BY started DESC "
                               "LIMIT 1", (domain,)).fetchone()
        return {"documenti": tot["n"], "token": tot["t"], "nuovi_documenti": new["n"], "nuovi_token": new["t"],
                "da_indicizzare": pend["n"], "per_fonte": by_source,
                "ultimo_addestramento": dict(last) if last else None}

    def status_path(self, domain: str) -> Path:
        return self.domain_dir(domain) / "stato.json"

    def write_status(self, domain: str, status: dict) -> None:
        p = self.status_path(domain)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(status, ensure_ascii=False, indent=2))
        tmp.replace(p)


def read_status(root: str | Path, domain: str) -> dict | None:
    p = Path(root) / domain / "stato.json"
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None
