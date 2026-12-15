"""Documenti su Google Drive (drive_docs.py): Biblioteca personale cercabile e analisi su richiesta."""
from __future__ import annotations

import hashlib
import math
from types import SimpleNamespace

import aiosqlite
from qdrant_client import AsyncQdrantClient, models

from alfred_agents import drive_docs as dd
from alfred_agents.actions import ActionManager
from alfred_agents.tools import Turn, current_turn
from alfred_google.drive import FOLDER_MIME


class HashEmbedder:
    dim = 64

    def _vec(self, text):
        v = [0.0] * self.dim
        for w in text.lower().split():
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1
        n = math.sqrt(sum(x * x for x in v)) or 1
        return [x / n for x in v]

    async def dense(self, texts):
        return [self._vec(t) for t in texts]

    def _sparse(self, text):
        idx = sorted({int(hashlib.md5(w.encode()).hexdigest(), 16) % 10000 for w in text.lower().split()})
        return models.SparseVector(indices=idx, values=[1.0] * len(idx))

    async def sparse_docs(self, texts):
        return [self._sparse(t) for t in texts]

    async def sparse_query(self, text):
        return self._sparse(text)


MANUALE = ("Manuale della caldaia Vaillant.\n\n" + "La pressione dell'impianto deve stare tra 1 e 1,5 bar. "
           "Se scende sotto 0,8 bar ricaricare dal rubinetto sotto la caldaia. " * 5 + "\n\n"
           + "Manutenzione annuale obbligatoria con il tecnico autorizzato e controllo dei fumi. " * 5)


class FakeDrive:
    """Un Drive in memoria: cartelle per (nome, genitore), file con contenuto."""

    def __init__(self):
        self.folders: dict[tuple[str, str], str] = {}
        self.items: dict[str, list[dict]] = {}
        self.data: dict[str, bytes] = {}
        self.downloads = 0

    async def find_folder(self, uid, name, parent=None):
        return self.folders.get((name, parent or "root"))

    async def create_folder(self, uid, name, parent=None):
        fid = f"f-{name}"
        self.folders[(name, parent or "root")] = fid
        self.items.setdefault(parent or "root", []).append({"id": fid, "name": name, "mimeType": FOLDER_MIME})
        return fid

    def put(self, folder, fid, name, text, modified="1", mime="text/plain"):
        self.items.setdefault(folder, [])
        self.items[folder] = [x for x in self.items[folder] if x["id"] != fid]
        self.items[folder].append({"id": fid, "name": name, "mimeType": mime, "modifiedTime": modified,
                                   "webViewLink": f"https://drive/{fid}", "size": len(text)})
        self.data[fid] = text.encode()

    async def files(self, uid, folder_id, depth=2):
        return [{**x, "path": ""} for x in self.items.get(folder_id, []) if x["mimeType"] != FOLDER_MIME]

    async def download(self, uid, f, max_bytes):
        self.downloads += 1
        return self.data[f["id"]], f["mimeType"], f["name"]


class FakeLLM:
    def __init__(self):
        self.calls = 0

    async def ainvoke(self, msgs):
        self.calls += 1
        return SimpleNamespace(content=f"appunti sezione {self.calls}")


def _google(drive, scope=True):
    async def has_scope(uid, s):
        return scope
    return SimpleNamespace(enabled=True, drive=drive, auth=SimpleNamespace(has_scope=has_scope))


async def _docs(tmp_path, drive, scope=True, llm=None):
    db = await aiosqlite.connect(tmp_path / "d.db")
    docs = dd.DriveDocs(db, _google(drive, scope), AsyncQdrantClient(":memory:"), HashEmbedder(), llm=llm)
    await docs.setup()
    return db, docs


async def test_biblioteca_indicizza_cerca_e_segue_i_cambi(tmp_path):
    drive = FakeDrive()
    db, docs = await _docs(tmp_path, drive)
    try:
        f = await docs.create_folders("fam_v")
        drive.put(f["library"], "m1", "caldaia.txt", MANUALE)
        r = await docs.sync_user("fam_v")
        assert (r["added"], r["errors"]) == (1, 0)
        hits = await docs.search("fam_v", "pressione caldaia bar")
        assert hits and hits[0]["name"] == "caldaia.txt" and "bar" in hits[0]["text"]
        assert await docs.search("fam_x", "pressione caldaia bar") == []      # la biblioteca è personale

        n = drive.downloads
        assert (await docs.sync_user("fam_v"))["added"] == 0 and drive.downloads == n   # non cambiato: non riletto

        drive.put(f["library"], "m1", "caldaia.txt", "Testo nuovo sul vaso di espansione. " * 10, modified="2")
        assert (await docs.sync_user("fam_v"))["updated"] == 1
        assert "espansione" in (await docs.search("fam_v", "vaso espansione"))[0]["text"]

        drive.items[f["library"]] = []
        assert (await docs.sync_user("fam_v"))["removed"] == 1
        assert await docs.search("fam_v", "vaso espansione") == [] and await docs.status("fam_v") == []
    finally:
        await db.close()


async def test_file_illeggibile_registrato(tmp_path):
    drive = FakeDrive()
    db, docs = await _docs(tmp_path, drive)
    try:
        f = await docs.create_folders("fam_v")
        drive.put(f["library"], "img", "foto.jpg", "xx", mime="image/jpeg")
        r = await docs.sync_user("fam_v")
        assert r["errors"] == 1
        st = await docs.status("fam_v")
        assert st[0]["status"] == "error" and "immagine" in st[0]["error"]
    finally:
        await db.close()


async def test_analisi_corta_e_lunga(tmp_path):
    drive, llm = FakeDrive(), FakeLLM()
    db, docs = await _docs(tmp_path, drive, llm=llm)
    try:
        f = await docs.create_folders("fam_v")
        drive.put(f["inbox"], "c1", "Contratto palestra.txt", "Durata 12 mesi con rinnovo tacito. Disdetta con PEC.")
        drive.put(f["inbox"], "c2", "Contratto luce.txt", ("Articolo. " + "parola " * 400 + "\n\n") * 40)
        found, where = await docs.find("fam_v", "contratto palestra")
        assert [x["id"] for x in found] == ["c1"] and where == "Da analizzare"
        out = await docs.analyze("fam_v", found[0])
        assert "rinnovo tacito" in out and llm.calls == 0              # corto: il testo intero all'esperto
        found, _ = await docs.find("fam_v", "contratto")
        assert len(found) == 2                                          # ambiguo: l'esperto chiede quale
        long_ = await docs.analyze("fam_v", next(x for x in found if x["id"] == "c2"), focus="costi")
        assert "letto per intero" in long_ and llm.calls >= 4 and "Sezione 1 di" in long_
    finally:
        await db.close()


async def test_tool_senza_permesso_e_cartelle_con_conferma(tmp_path):
    from alfred_agents import assistant_tools as at
    drive = FakeDrive()
    db, docs = await _docs(tmp_path, drive, scope=False)
    actions = ActionManager()
    at.configure(google=None, actions=actions, briefing=None)
    dd.configure(docs)
    turn = Turn(user_id="fam_v", profile={}, user_text="analizza il contratto")
    tok = current_turn.set(turn)
    try:
        assert "ricollegare Google" in await dd.analizza_documento.ainvoke({"nome": "contratto"})
        docs.google = _google(drive, True)
        assert "mancano le cartelle" in await dd.biblioteca_drive.ainvoke({})
        assert "conferma" in await dd.crea_cartelle_drive.ainvoke({})
        assert not drive.folders                                        # niente senza il tocco dell'utente
        prop = turn.proposals[0]["payload"]
        assert prop["kind"] == "drive.folders"
        await actions.confirm(prop["proposalId"], "fam_v", True)
        assert ("Biblioteca", "f-Alfred") in drive.folders and ("Da analizzare", "f-Alfred") in drive.folders
        assert "vuota" in await dd.documenti_da_analizzare.ainvoke({})
        assert "Nessun file" in await dd.analizza_documento.ainvoke({"nome": "contratto"})
    finally:
        current_turn.reset(tok)
        dd.configure(None)
        await db.close()


def test_non_tocca_i_documenti_personali():
    """La sezione Documenti (documents.py) resta fuori dai modelli: questo modulo non la importa."""
    import inspect
    src = inspect.getsource(dd)
    assert "from .documents" not in src and "import documents" not in src and "from . import documents" not in src


async def test_cartelle_anche_senza_permesso_di_lettura(tmp_path):
    """Con il solo permesso dei backup (drive.file) le cartelle si creano; Alfred avvisa che per leggere serve
    ricollegare Google."""
    from alfred_agents import assistant_tools as at
    from alfred_google.oauth import DRIVE_SCOPE
    drive = FakeDrive()
    db = await aiosqlite.connect(tmp_path / "d.db")

    async def has_scope(uid, s):
        return s == DRIVE_SCOPE                       # solo backup, niente lettura
    docs = dd.DriveDocs(db, SimpleNamespace(enabled=True, drive=drive, auth=SimpleNamespace(has_scope=has_scope)))
    await docs.setup()
    actions = ActionManager()
    at.configure(google=None, actions=actions, briefing=None)
    dd.configure(docs)
    turn = Turn(user_id="fam_v", profile={}, user_text="crea le cartelle su drive")
    tok = current_turn.set(turn)
    try:
        out = await dd.crea_cartelle_drive.ainvoke({})
        assert "conferma" in out and "ricollegare Google" in out
        _, res = await actions.confirm(turn.proposals[0]["payload"]["proposalId"], "fam_v", True)
        assert ("Biblioteca", "f-Alfred") in drive.folders and "ricollega Google" in res["message"]
        assert "ricollegare Google" in await dd.documenti_da_analizzare.ainvoke({})   # leggere: serve il permesso
    finally:
        current_turn.reset(tok)
        dd.configure(None)
        await db.close()
