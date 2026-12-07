"""Fonti del corpus: ognuna restituisce documenti (Doc) nuovi o cambiati dall'ultima esecuzione.

Rispetto per i siti: User-Agent con contatto, pause tra le richieste, limiti per esecuzione. Le fonti sono
sincrone (httpx.Client): girano nel lavoro settimanale, non nel server di Alfred.
"""
from __future__ import annotations

import io
import logging
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from .corpus import CorpusStore, Doc
from .domains import DomainSources

log = logging.getLogger(__name__)

USER_AGENT = "AlfredCorpusBot/1.0 (assistente di famiglia; uso personale; contatto: vedi OPENALEX_MAILTO)"
OPEN_LICENSES = ("creativecommons.org/licenses/by/", "creativecommons.org/licenses/by-sa/",
                 "creativecommons.org/publicdomain/zero/")


def client(contact: str = "") -> httpx.Client:
    ua = USER_AGENT.replace("vedi OPENALEX_MAILTO", contact) if contact else USER_AGENT
    return httpx.Client(headers={"User-Agent": ua}, timeout=60, follow_redirects=True)


class Source:
    name = "base"

    def fetch(self, store: CorpusStore, d: DomainSources, http: httpx.Client, limit: int) -> Iterator[Doc]:
        raise NotImplementedError


# ====================================================================== Wikipedia
class Wikipedia(Source):
    """Voci delle categorie della disciplina (con sottocategorie fino a `wiki_depth`). Una voce si riscarica solo
    se la sua revisione è cambiata: così il corpus segue gli aggiornamenti di Wikipedia."""
    name = "wikipedia"
    pause = 0.2

    def _api(self, http: httpx.Client, lang: str, **params) -> dict:
        r = http.get(f"https://{lang}.wikipedia.org/w/api.php", params={"format": "json", "formatversion": 2, **params})
        r.raise_for_status()
        time.sleep(self.pause)
        return r.json()

    def _members(self, http: httpx.Client, lang: str, category: str, depth: int, seen_cats: set,
                 pages: dict, cap: int) -> None:
        prefix = "Categoria:" if lang == "it" else "Category:"
        title = category if category.startswith(prefix) else prefix + category
        if title in seen_cats or len(pages) >= cap:
            return
        seen_cats.add(title)
        cont: dict = {}
        subcats = []
        while len(pages) < cap:
            data = self._api(http, lang, action="query", list="categorymembers", cmtitle=title, cmlimit=500,
                             cmtype="page|subcat", **cont)
            for m in data.get("query", {}).get("categorymembers", []):
                if m.get("ns") == 14:
                    subcats.append(m["title"])
                elif m.get("ns") == 0:
                    pages.setdefault(m["pageid"], m["title"])
            if "continue" not in data:
                break
            cont = data["continue"]
        if depth > 0:
            for sc in subcats:
                self._members(http, lang, sc, depth - 1, seen_cats, pages, cap)

    def fetch(self, store, d, http, limit):
        per_lang = max(1, limit // max(1, len(d.wiki)))
        for lang, cats in d.wiki.items():
            pages: dict[int, str] = {}
            seen: set[str] = set()
            for cat in cats:
                self._members(http, lang, cat, d.wiki_depth, seen, pages, cap=per_lang * 20)
            ids = list(pages)
            done = 0
            for i in range(0, len(ids), 50):            # revisioni a blocchi di 50, testo solo se cambiato
                part = ids[i:i + 50]
                info = self._api(http, lang, action="query", prop="info", pageids="|".join(map(str, part)))
                for p in info.get("query", {}).get("pages", []):
                    doc_id = f"wiki:{lang}:{p['pageid']}"
                    rev = str(p.get("lastrevid", ""))
                    if store.version(doc_id) == rev:
                        continue
                    ex = self._api(http, lang, action="query", prop="extracts", explaintext=1,
                                   exsectionformat="plain", pageids=p["pageid"])
                    pg = (ex.get("query", {}).get("pages") or [{}])[0]
                    text = pg.get("extract") or ""
                    text = re.split(r"\n(?:Bibliografia|Note|Voci correlate|Collegamenti esterni|References|"
                                    r"See also|External links|Further reading)\n", text)[0]
                    yield Doc(id=doc_id, source="wikipedia", title=p.get("title", ""), lang=lang, version=rev,
                              url=f"https://{lang}.wikipedia.org/?curid={p['pageid']}",
                              license="CC BY-SA 4.0 (Wikipedia)", text=f"{p.get('title', '')}\n\n{text}")
                    done += 1
                    if done >= per_lang:
                        break
                if done >= per_lang:
                    break


# ====================================================================== arXiv
NS = {"oai": "http://www.openarchives.org/OAI/2.0/", "ax": "http://arxiv.org/OAI/arXiv/"}


class Arxiv(Source):
    """Nuovi articoli dalla data dell'ultima esecuzione (OAI-PMH). Riassunto sempre (metadati CC0); testo completo
    dal PDF solo con licenza aperta. arXiv chiede pause di qualche secondo: le rispettiamo."""
    name = "arxiv"
    oai = "https://export.arxiv.org/oai2"
    pause = 3.0
    max_pages = 6
    max_pdf = 25

    def __init__(self, since: str | None = None):
        import os
        self.since = since or os.getenv("ARXIV_SINCE") or None

    def _records(self, http: httpx.Client, arxiv_set: str, since: str, pages: int = 6) -> Iterator[ET.Element]:
        params = {"verb": "ListRecords", "metadataPrefix": "arXiv", "set": arxiv_set, "from": since}
        for _ in range(pages):
            r = http.get(self.oai, params=params)
            if r.status_code == 503:              # "riprova tra N secondi"
                time.sleep(min(60, int(r.headers.get("Retry-After", "20"))))
                continue
            r.raise_for_status()
            root = ET.fromstring(r.content)
            yield from root.iterfind(".//oai:record", NS)
            token = root.find(".//oai:resumptionToken", NS)
            time.sleep(self.pause)
            if token is None or not (token.text or "").strip():
                return
            params = {"verb": "ListRecords", "resumptionToken": token.text.strip()}

    def _pdf_text(self, http: httpx.Client, arxiv_id: str) -> str:
        from pypdf import PdfReader
        r = http.get(f"https://arxiv.org/pdf/{arxiv_id}")
        time.sleep(self.pause)
        if r.status_code != 200 or not r.content.startswith(b"%PDF"):
            return ""
        reader = PdfReader(io.BytesIO(r.content))
        text = "\n".join((p.extract_text() or "") for p in reader.pages[:60])
        return re.split(r"\n\s*(?:References|REFERENCES|Bibliography)\s*\n", text)[0]

    def fetch(self, store, d, http, limit):
        last, _ = store.last_run(d.name, self.name)
        if last:
            since = datetime.fromtimestamp(last, timezone.utc).strftime("%Y-%m-%d")
        else:   # primo giro: ARXIV_SINCE (es. 2022-01-01) per recuperare gli anni passati, altrimenti un mese
            since = self.since or (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
        pages = max(self.max_pages, limit // 100)
        cats = set(d.arxiv_categories)
        kws = tuple(k.lower() for k in d.arxiv_keywords)
        n = pdfs = 0
        for s in d.arxiv_sets:
            for rec in self._records(http, s, since, pages):
                meta = rec.find(".//ax:arXiv", NS)
                if meta is None:
                    continue
                rec_cats = set((meta.findtext("ax:categories", "", NS) or "").split())
                if not rec_cats & cats:
                    continue
                title = " ".join((meta.findtext("ax:title", "", NS) or "").split())
                abstract = " ".join((meta.findtext("ax:abstract", "", NS) or "").split())
                if kws and not any(k in (title + " " + abstract).lower() for k in kws):
                    continue
                aid = meta.findtext("ax:id", "", NS)
                lic = meta.findtext("ax:license", "", NS) or ""
                open_lic = any(o in lic for o in OPEN_LICENSES)
                body = ""
                if open_lic and pdfs < max(self.max_pdf, limit // 4):
                    try:
                        body = self._pdf_text(http, aid)
                        pdfs += 1
                    except Exception as e:  # noqa: BLE001 — un PDF rotto non ferma la fonte
                        log.warning("arXiv %s: PDF non leggibile (%s)", aid, e)
                text = f"{title}\n\n{abstract}" + (f"\n\n{body}" if body else "")
                yield Doc(id=f"arxiv:{aid}", source="arxiv", title=title, url=f"https://arxiv.org/abs/{aid}",
                          lang="en", version=meta.findtext("ax:updated", "", NS) or meta.findtext("ax:created", "", NS),
                          license=(lic or "arXiv (solo riassunto, CC0)") if body else "riassunto arXiv (CC0)",
                          text=text)
                n += 1
                if n >= limit:
                    return


# ====================================================================== OpenStax
class OpenStax(Source):
    """Libri universitari OpenStax (CC BY 4.0) dai sorgenti CNXML su GitHub. Si riscaricano solo se il repository
    ha un commit nuovo."""
    name = "openstax"

    def fetch(self, store, d, http, limit):
        kws = tuple(k.lower() for k in d.openstax_keywords)
        n = 0
        for repo in d.openstax:
            r = http.get(f"https://api.github.com/repos/{repo}/commits/main",
                         headers={"Accept": "application/vnd.github+json"})
            if r.status_code != 200:
                log.warning("OpenStax %s: commit non leggibile (%s)", repo, r.status_code)
                continue
            commit = r.json().get("sha", "")
            _, cursor = store.last_run(d.name, f"{self.name}:{repo}")
            if cursor == commit:
                continue
            z = http.get(f"https://codeload.github.com/{repo}/zip/refs/heads/main")
            z.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
                for name in zf.namelist():
                    if not name.endswith("index.cnxml") or "/modules/" not in name:
                        continue
                    title, text = cnxml_text(zf.read(name))
                    if kws and not any(k in (title + text[:3000]).lower() for k in kws):
                        continue
                    module = name.split("/modules/")[1].split("/")[0]
                    yield Doc(id=f"openstax:{repo}:{module}", source="openstax", title=title, lang="en",
                              url=f"https://github.com/{repo}/tree/main/modules/{module}", version=commit,
                              license="CC BY 4.0 (OpenStax)", text=text)
                    n += 1
                    if n >= limit:
                        break
            store.set_run(d.name, f"{self.name}:{repo}", int(time.time()), commit)
            if n >= limit:
                return


def cnxml_text(raw: bytes) -> tuple[str, str]:
    """Testo leggibile da un modulo CNXML: titoli, paragrafi, elenchi, esempi; le formule MathML in forma lineare."""
    root = ET.fromstring(raw)

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    title = ""
    for el in root.iter():
        if local(el.tag) == "title" and (el.text or "").strip():
            title = " ".join(el.text.split())
            break
    parts: list[str] = []
    for el in root.iter():
        t = local(el.tag)
        if t in ("para", "title", "item", "caption", "term") and el is not root:
            txt = " ".join("".join(el.itertext()).split())
            if txt and (not parts or parts[-1].removeprefix("## ") != txt):
                parts.append(("## " if t == "title" else "") + txt)
    return title, "\n\n".join(parts)


# ====================================================================== file dell'utente
class UserFiles(Source):
    """Cartella CORPUS_DIR/<disciplina>/miei: PDF, Markdown, testo, LaTeX. Uso solo per il modello privato."""
    name = "miei"
    exts = (".pdf", ".md", ".txt", ".tex")

    def fetch(self, store, d, http, limit):
        folder = store.domain_dir(d.name) / "miei"
        n = 0
        for p in sorted(folder.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in self.exts:
                continue
            st = p.stat()
            version = f"{int(st.st_mtime)}-{st.st_size}"
            doc_id = f"miei:{p.relative_to(folder).as_posix()}"
            if store.version(doc_id) == version:
                continue
            try:
                text = read_file(p)
            except Exception as e:  # noqa: BLE001
                log.warning("File %s non leggibile: %s", p, e)
                continue
            yield Doc(id=doc_id, source="miei", title=p.stem, url=f"file://{p.relative_to(store.root).as_posix()}",
                      license="privato: solo per il modello dell'utente", version=version, text=text)
            n += 1
            if n >= limit:
                return


def read_file(p: Path) -> str:
    if p.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(p))
        return "\n".join((pg.extract_text() or "") for pg in reader.pages)
    return p.read_text(errors="ignore")


ALL_SOURCES: dict[str, Source] = {s.name: s for s in (UserFiles(), Wikipedia(), OpenStax(), Arxiv())}
