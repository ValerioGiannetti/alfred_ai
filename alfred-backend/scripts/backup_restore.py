"""Ripristino di un backup di Alfred (backup.py).

1) Aprire un backup in una cartella (non tocca niente di Alfred):

    docker compose exec alfred python scripts/backup_restore.py /data/backup/alfred-20261214-033000.tar.gz.enc /data/ripristino

   Il file può venire anche da Google Drive (cartella "Alfred backup"): copialo sul server e usa quel percorso.
   La chiave è BACKUP_KEY (dal .env, o da `--chiave-da-tastiera` se il server è nuovo e il .env non c'è più).

2) Rimettere i dati al loro posto (Alfred FERMO, come root sul server):

    docker compose stop alfred
    # database (le scansioni del corpo e i documenti sono qui dentro)
    docker compose run --rm --no-deps -v $PWD/ripristino:/r alfred sh -c 'cp /r/db/* /data/'
    # progetti e file piccoli
    docker compose run --rm --no-deps -v $PWD/ripristino:/r alfred sh -c 'cp -a /r/progetti/. /data/progetti/; cp /r/data/* /data/'
    docker compose start alfred

   (dentro il container la cartella dei progetti può essere diversa: vedi PROJECTS_DIR nel .env)

3) Memoria a lungo termine (Qdrant), con Alfred acceso:

    docker compose exec alfred python scripts/backup_restore.py --qdrant /data/ripristino

   carica ogni `qdrant/<collection>.snapshot` nella sua collection (la sostituisce).
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alfred_agents import backup as bk  # noqa: E402


def open_backup(src: Path, dest: Path, key: str | None) -> dict:
    dest.mkdir(parents=True, exist_ok=True)
    plain = src
    if src.name.endswith(".enc"):
        if not key:
            raise SystemExit("Il backup è cifrato: serve BACKUP_KEY (o --chiave-da-tastiera)")
        plain = dest / "archivio.tar.gz"
        with src.open("rb") as a, plain.open("wb") as b:
            bk.decrypt(a, b, key)
    with tarfile.open(plain, "r:gz") as tar:
        tar.extractall(dest, filter="data")
    if plain != src:
        plain.unlink()
    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    for arc, meta in manifest["files"].items():
        f = dest / arc
        if not f.is_file() or f.stat().st_size != meta["size"] or (meta.get("sha256") and bk._sha(f) != meta["sha256"]):
            raise SystemExit(f"File rovinato nel backup: {arc}")
    return manifest


async def restore_qdrant(folder: Path, url: str, key: str | None) -> None:
    import httpx
    headers = {"api-key": key} if key else {}
    async with httpx.AsyncClient(base_url=url.rstrip("/"), headers=headers, timeout=1800) as h:
        for snap in sorted((folder / "qdrant").glob("*.snapshot")):
            name = snap.stem
            with snap.open("rb") as f:
                r = await h.post(f"/collections/{name}/snapshots/upload", params={"priority": "snapshot"},
                                 files={"snapshot": (snap.name, f, "application/octet-stream")})
            r.raise_for_status()
            print(f"Memoria ripristinata: {name}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("backup", nargs="?", help="file del backup (.tar.gz.enc o .tar.gz)")
    ap.add_argument("cartella", nargs="?", help="dove aprirlo")
    ap.add_argument("--qdrant", metavar="CARTELLA", help="carica in Qdrant gli snapshot di un backup già aperto")
    ap.add_argument("--chiave-da-tastiera", action="store_true", help="chiede BACKUP_KEY invece di leggerla dal .env")
    a = ap.parse_args()
    if a.qdrant:
        url = os.getenv("QDRANT_URL") or "http://alfred_qdrant:6333"
        asyncio.run(restore_qdrant(Path(a.qdrant), url, os.getenv("QDRANT_API_KEY")))
        return
    if not a.backup or not a.cartella:
        ap.error("servono il file del backup e la cartella dove aprirlo")
    key = getpass.getpass("BACKUP_KEY: ") if a.chiave_da_tastiera else os.getenv("BACKUP_KEY")
    m = open_backup(Path(a.backup), Path(a.cartella), key)
    kinds = [k.split("/")[0] for k in m["files"]]
    print(f"Backup del {m['created']} aperto in {a.cartella}: "
          f"{kinds.count('db')} database, {kinds.count('qdrant')} collection, {kinds.count('progetti')} file dei "
          f"progetti, {kinds.count('data')} altri file. Tutto integro. Passi successivi: vedi l'inizio di questo file.")


if __name__ == "__main__":
    main()
