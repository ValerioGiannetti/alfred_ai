"""I progetti dell'Officina come cartelle di file sul server, da prendere con scp, rsync o VS Code Remote.

    <PROJECTS_DIR>/<utente>/<id>-<nome-progetto>/
        README.md            obiettivo, stato, passi da spuntare, componenti, elenco dei file
        componenti.csv       distinta base (si apre con Excel o LibreOffice)
        fonti.md             datasheet e documentazione (note di tipo "fonte")
        firmware/main.ino    il codice, nel percorso scelto dall'Officina (filename) …
        codice/<titolo>.cpp  … oppure derivato da titolo e linguaggio
        schemi/<titolo>.md   collegamenti pin per pin
        note/<titolo>.md     appunti

La cartella si rigenera a ogni modifica del progetto: è una COPIA di quello che c'è nel database (la fonte vera
resta il database, che l'app e l'Officina usano). Si scrive prima in una cartella temporanea e poi si sostituisce,
così chi la sta copiando non trova mai un progetto a metà. Le modifiche fatte a mano nella cartella vengono
sovrascritte: per cambiare il codice chiedilo all'Officina, o copia il progetto altrove.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
import shutil
import unicodedata
from pathlib import Path, PurePosixPath

log = logging.getLogger(__name__)

EXT = {"arduino": ".ino", "ino": ".ino", "cpp": ".cpp", "c++": ".cpp", "c": ".c", "h": ".h", "hpp": ".hpp",
       "python": ".py", "py": ".py", "micropython": ".py", "kotlin": ".kt", "kt": ".kt", "java": ".java",
       "dart": ".dart", "javascript": ".js", "js": ".js", "typescript": ".ts", "ts": ".ts", "json": ".json",
       "yaml": ".yaml", "yml": ".yaml", "ini": ".ini", "toml": ".toml", "bash": ".sh", "sh": ".sh",
       "shell": ".sh", "html": ".html", "css": ".css", "markdown": ".md", "md": ".md", "sql": ".sql",
       "openscad": ".scad", "scad": ".scad", "gcode": ".gcode", "csv": ".csv", "text": ".txt", "txt": ".txt"}
RESERVED = {"readme.md", "componenti.csv", "fonti.md"}
SAFE_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_FILE = 300_000


def slug(text: str, fallback: str = "progetto") -> str:
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:48].strip("-")
    return t or fallback


def safe_relpath(name: str | None) -> str | None:
    """Percorso relativo sicuro dentro il progetto ('firmware/main.ino'), oppure None se non valido:
    niente percorsi assoluti, niente '..', al massimo 4 livelli, solo lettere, numeri, punto, trattino, trattino basso."""
    if not name:
        return None
    p = PurePosixPath(name.strip().replace("\\", "/"))
    parts = p.parts
    if not parts or p.is_absolute() or len(parts) > 4 or any(not SAFE_PART.match(x) or x in (".", "..")
                                                             for x in parts):
        return None
    rel = str(p)
    return None if rel.lower() in RESERVED else rel


def note_path(note: dict) -> str:
    """Dove finisce una nota: il filename scelto dall'Officina, altrimenti cartella per tipo + titolo + estensione."""
    rel = safe_relpath(note.get("filename"))
    if rel:
        return rel
    kind = note.get("kind")
    base = slug(note.get("title") or "", f"nota-{note.get('id')}")
    if kind == "codice":
        return f"codice/{base}{EXT.get((note.get('lang') or '').lower(), '.txt')}"
    if kind == "schema":
        return f"schemi/{base}.md"
    return f"note/{base}.md"


def drawing_path(d: dict) -> str:
    """Disegno del progetto: SVG (si apre nel browser) e, accanto, il JSON da cui è generato."""
    return f"disegni/{slug(d.get('title') or '', 'disegno-' + str(d.get('id')))}.svg"


def _md_cell(v) -> str:
    return str(v if v is not None else "").replace("|", "\\|").replace("\n", " ")


def readme(p: dict, files: list[str]) -> str:
    done = sum(1 for s in p["steps"] if s["done"])
    status = {"active": "in corso", "paused": "in pausa", "done": "finito"}.get(p["status"], p["status"])
    out = [f"# {p['title']}", "",
           "> Generato da Alfred (Officina). Questa cartella si riscrive a ogni modifica del progetto: "
           "le modifiche fatte qui a mano si perdono.", ""]
    if p.get("goal"):
        out += [f"**Obiettivo:** {p['goal']}", ""]
    out += [f"**Stato:** {status} · passi {done}/{len(p['steps'])} · componenti {p['cost']:.2f} € "
            f"(da comprare {p['to_buy']:.2f} €)", ""]
    if p["steps"]:
        out += ["## Passi", ""]
        for s in p["steps"]:
            out.append(f"- [{'x' if s['done'] else ' '}] {s['idx']}. {s['title']}")
            if s.get("detail"):
                out.append(f"      {s['detail']}")
        out.append("")
    if p["parts"]:
        out += ["## Componenti", "", "| Qtà | Componente | Prezzo | Stato | Link |", "|---|---|---|---|---|"]
        for x in p["parts"]:
            price = f"{x['price']:.2f} €" if x["price"] is not None else "da verificare"
            link = f"[link]({x['url']})" if x.get("url") else ""
            out.append(f"| {x['qty']} | {_md_cell(x['name'])} | {price} | {x['status']} | {link} |")
        out.append("")
    drawings = [(d["title"], d.get("_path") or drawing_path(d)) for d in p.get("drawings") or []]
    if drawings:
        out += ["## Disegni", ""]
        for title, path in drawings:
            out += [f"### {title}", "", f"![{title}]({path})", ""]
    models = p.get("cad") or []
    if models:
        out += ["## Modelli 3D", ""]
        for m in models:
            i = m.get("info") or {}
            size = i.get("ingombro_totale_mm")
            out += [f"### {m['title']} (v{m['version']}, {m['material']})", "",
                    f"![{m['title']}](cad/{m['name']}/tavola.png)", ""]
            if size:
                out.append(f"Ingombro {size[0]} × {size[1]} × {size[2]} mm · massa {i.get('massa_totale_g')} g")
            out.append(f"File: `cad/{m['name']}/` — STEP per altri CAD, STL per lo slicer, `modello.py` "
                       f"(build123d) per modificarlo.")
            for x in i.get("pezzi", []):
                st = x.get("stampa") or {}
                out.append(f"- **{x['nome']}**: {x['ingombro_mm'][0]}×{x['ingombro_mm'][1]}×{x['ingombro_mm'][2]} "
                           f"mm, {x.get('massa_g')} g, stampa {st.get('orientamento_consigliato', '-')}, "
                           f"sbalzi {st.get('sbalzi_percento', '-')}%")
            out.append("")
    pcbs = p.get("pcb") or []
    if pcbs:
        out += ["## Circuiti stampati (KiCad)", ""]
        for b in pcbs:
            s = b.get("summary") or {}
            size = s.get("size_mm") or ["?", "?"]
            out += [f"### {b['title']} (v{b['version']})", "", f"![anteprima](pcb/{b['name']}/anteprima.svg)", "",
                    f"Scheda {size[0]} × {size[1]} mm, {len(s.get('parts', []))} componenti, "
                    f"{len(s.get('nets', []))} reti. Apri `pcb/{b['name']}/{b['name']}.kicad_pro` in KiCad; i passi "
                    f"sono in `pcb/{b['name']}/LEGGIMI.md`.", ""]
            out += [f"- ⚠️ {w}" for w in s.get("warnings", [])] + ([""] if s.get("warnings") else [])
    if files:
        out += ["## File", ""] + [f"- [`{f}`]({f})" for f in files] + [""]
    return "\n".join(out)


def bom_csv(p: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")            # ";" perché Excel in italiano usa la virgola per i decimali
    w.writerow(["quantita", "componente", "prezzo_unitario_eur", "stato", "link", "note"])
    for x in p["parts"]:
        price = f"{x['price']:.2f}".replace(".", ",") if x["price"] is not None else ""
        w.writerow([x["qty"], x["name"], price, x["status"], x.get("url") or "", x.get("notes") or ""])
    return buf.getvalue()


def render(p: dict) -> dict[str, str]:
    """Tutti i file del progetto: {percorso relativo: contenuto}."""
    files: dict[str, str] = {}
    sources = []
    for n in p["notes"]:
        if n["kind"] == "fonte":
            sources.append(f"## {n['title']}\n\n{n['body']}\n")
            continue
        path = note_path(n)
        if path in files:                           # due note con lo stesso nome: la seconda prende l'id
            stem, dot, ext = path.rpartition(".")
            path = f"{stem}-{n['id']}.{ext}" if dot else f"{path}-{n['id']}"
        files[path] = n["body"][:MAX_FILE]
    for d in p.get("drawings") or []:
        path = drawing_path(d)
        if path in files:
            path = path[:-4] + f"-{d['id']}.svg"
        d["_path"] = path
        files[path] = d["svg"]
        files[path[:-4] + ".json"] = json.dumps({"tipo": d["kind"], "titolo": d["title"],
                                                 "spec": json.loads(d["spec"])}, ensure_ascii=False, indent=2)
    if sources:
        files["fonti.md"] = f"# Fonti · {p['title']}\n\n" + "\n".join(sources)
    if p["parts"]:
        files["componenti.csv"] = bom_csv(p)
    files["README.md"] = readme(p, sorted(f for f in files if f != "README.md"))
    return files


class ProjectFiles:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def user_dir(self, uid: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_-]+", "-", uid or "").strip("-.")[:64]
        return self.root / (safe or "utente")

    def folder(self, uid: str, p: dict) -> Path:
        return self.user_dir(uid) / f"{p['id']}-{slug(p['title'])}"

    def relpath(self, uid: str, p: dict, file: str | None = None) -> str:
        """Percorso da mostrare all'utente, relativo alla cartella dei progetti."""
        rel = self.folder(uid, p).relative_to(self.root)
        return str(rel / file) if file else str(rel)

    def write(self, uid: str, p: dict, binaries: dict[str, bytes] | None = None) -> Path:
        """Riscrive la cartella del progetto (sincrona: chiamala in un thread)."""
        target = self.folder(uid, p)
        base = self.user_dir(uid)
        base.mkdir(parents=True, exist_ok=True)
        tmp = base / f".tmp-{p['id']}"
        shutil.rmtree(tmp, ignore_errors=True)
        for rel, content in render(p).items():
            f = tmp / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(content, encoding="utf-8")
        for rel, data in (binaries or {}).items():
            if safe_relpath(rel) is None:
                continue
            f = tmp / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        # il titolo può essere cambiato: via le vecchie cartelle dello stesso id
        for old in base.glob(f"{p['id']}-*"):
            if old.is_dir() and old != target:
                shutil.rmtree(old, ignore_errors=True)
        shutil.rmtree(target, ignore_errors=True)
        tmp.rename(target)
        return target

    def remove(self, uid: str, pid: int) -> None:
        for old in self.user_dir(uid).glob(f"{pid}-*"):
            if old.is_dir():
                shutil.rmtree(old, ignore_errors=True)
