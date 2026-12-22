"""Esporta le tracce di Alfred in dataset di addestramento, uno per esperto.

    docker exec alfred_backend python scripts/export_sft.py                     # tutto, qualità "ok"
    docker exec alfred_backend python scripts/export_sft.py --min good          # solo le risposte con 👍
    docker exec alfred_backend python scripts/export_sft.py --experts cuoco,istruzione --days 90
    docker exec alfred_backend python scripts/export_sft.py --stats             # solo i conteggi

Scrive data/sft/<esperto>/train.jsonl e test.jsonl (+ data/sft/stats.json), accanto al database.
- anonimizza: nomi dei profili → nomi finti, email, telefoni, IBAN, codici fiscali, indirizzi;
- "pratiche" (documenti e burocrazia personale) non si esporta mai;
- per default esclude anche i dati più delicati: email (comunicazioni, briefing) e salute (nutritionist,
  personal_trainer). Si includono solo chiedendoli per nome (--experts nutritionist): in quel caso addestra in
  casa o su RunPod Secure Cloud, non su Community Cloud;
- il test è stabile (per hash dell'id): non finisce mai nel train di un'esportazione successiva.
Copia la cartella sulla macchina di addestramento: `docker cp alfred_backend:/data/sft ./sft`.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from alfred_agents.config import Settings  # noqa: E402
from alfred_agents.sft import Anonymizer, build  # noqa: E402
from alfred_agents.traces import TraceStore  # noqa: E402


ALWAYS_EXCLUDED = {"pratiche"}
# esperti con contenuto di email o dati di salute: fuori, a meno di chiederli per nome
SENSITIVE = {"comunicazioni": "email", "briefing": "email", "nutritionist": "salute", "personal_trainer": "salute"}


def resolve_exclude(exclude_arg: str | None, experts: set[str] | None) -> tuple[set[str], list[str]]:
    """Esperti da escludere e avvisi. --exclude esplicito sostituisce i delicati predefiniti; "pratiche" resta sempre
    fuori. Senza --exclude, un esperto delicato entra solo se chiesto per nome con --experts."""
    if exclude_arg is not None:
        exclude = {e.strip() for e in exclude_arg.split(",") if e.strip()}
    else:
        exclude = set(SENSITIVE) - (experts or set())
    exclude |= ALWAYS_EXCLUDED
    included = sorted((experts or set(SENSITIVE)) & (set(SENSITIVE) - exclude))
    warnings = [f"attenzione: {e} contiene dati di {SENSITIVE[e]}: addestra in casa o su RunPod Secure Cloud"
                for e in included]
    return exclude, warnings


async def real_names(db, user_ids: set[str]) -> list[str]:
    """Nomi da anonimizzare: quelli nei profili degli utenti presenti nelle tracce (nome, cognome, familiari)."""
    from alfred_agents.store import Store
    store = Store.__new__(Store)
    store.db = db
    names: list[str] = []
    for uid in user_ids:
        try:
            p = await store.profile(uid)
        except Exception:  # noqa: BLE001
            continue
        for key in ("name", "first_name", "last_name", "surname", "partner", "nickname"):
            v = p.get(key)
            if isinstance(v, str):
                names += v.split()
        for v in p.get("family") or p.get("children") or []:
            if isinstance(v, str):
                names.append(v)
            elif isinstance(v, dict) and v.get("name"):
                names.append(v["name"])
    return names


def write_jsonl(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", choices=["good", "ok"], default="ok", help="good = solo 👍; ok = senza segnali negativi")
    ap.add_argument("--days", type=int, default=0, help="solo gli ultimi N giorni (0 = tutto)")
    ap.add_argument("--experts", default="", help="elenco separato da virgole (vuoto = tutti)")
    ap.add_argument("--exclude", default=None,
                    help="esperti da non esportare (predefinito: comunicazioni, briefing, nutritionist, "
                         "personal_trainer, tranne quelli chiesti con --experts); pratiche è sempre escluso")
    ap.add_argument("--test-pct", type=int, default=10)
    ap.add_argument("--mix-general", type=float, default=0.2)
    ap.add_argument("--out", default="")
    ap.add_argument("--names", default="", help="altri nomi veri da anonimizzare (familiari, amici), separati da virgole")
    ap.add_argument("--stats", action="store_true")
    args = ap.parse_args()

    import aiosqlite
    settings = Settings()
    out = Path(args.out) if args.out else Path(settings.db_path).parent / "sft"
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row        # come lo Store di Alfred (i profili si leggono per nome di colonna)
        ts = TraceStore(db)
        await ts.setup()
        if args.stats:
            for name, s in (await ts.stats()).items():
                print(f"{name:18} {s['total']:5} risposte · 👍 {s['up']:4} · 👎 {s['down']:4} · corrette {s['corrected']:4}")
            return
        since = int((time.time() - args.days * 86400) * 1000) if args.days else 0
        experts = {e.strip() for e in args.experts.split(",") if e.strip()} or None
        rows = await ts.rows(since, experts | {"alfred"} if experts else None)   # alfred serve per il mix
        extra = [n.strip() for n in args.names.split(",") if n.strip()]
        anon = Anonymizer(await real_names(db, {r["user_id"] for r in rows}) + extra)

    exclude, warnings = resolve_exclude(args.exclude, experts)
    for w in warnings:
        print(w)
    ex = build(rows, anon, args.min, args.test_pct, exclude, args.mix_general)
    stats = {}
    for name in sorted(set(ex.train) | set(ex.test)):
        if experts and name not in experts:
            continue
        write_jsonl(out / name / "train.jsonl", ex.train.get(name, []))
        write_jsonl(out / name / "test.jsonl", ex.test.get(name, []))
        stats[name] = {"train": len(ex.train.get(name, [])), "test": len(ex.test.get(name, []))}
        print(f"{name:18} train {stats[name]['train']:5} · test {stats[name]['test']:4}")
    print("scartati:", dict(ex.skipped))
    (out / "stats.json").parent.mkdir(parents=True, exist_ok=True)
    (out / "stats.json").write_text(json.dumps({"exported": time.strftime("%Y-%m-%d %H:%M"), "min": args.min,
                                                "experts": stats, "skipped": dict(ex.skipped)}, indent=2))
    print(f"Scritto in {out}")


if __name__ == "__main__":
    asyncio.run(main())
