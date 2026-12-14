"""Collaudo di Alfred con i servizi VERI (Groq, Qdrant, sandbox): da lanciare sul server dopo ogni aggiornamento.

    docker compose exec alfred python scripts/collaudo.py              # tutto (~2-4 minuti, pochi centesimi)
    docker compose exec alfred python scripts/collaudo.py --rapido     # senza missione di scoperta
    docker compose exec alfred python scripts/collaudo.py --solo cad   # una parte sola

Prova, una per una:
  ambiente     variabili, database scrivibile, Qdrant, modello di segmentazione del corpo
  groq         una risposta del modello veloce e di quello principale
  router       12 frasi tipiche → esperto giusto (compreso un progetto che parla di battito)
  domini       una frase per ognuno dei 19 esperti: router da solo e con le reti di sicurezza (routing_cues)
  ingegneri    una domanda a ciascuno dei 4 ingegneri, con i loro strumenti di calcolo
  cad          un modello build123d nella sandbox, GLB e pacchetto di stampa
  corpo        ricostruzione 3D da un giro simulato (sagome, giro, colori)
  scoperta     una mini missione evolutiva vera (6 programmi) sul problema dei cerchi
  server       (con COLLAUDO_TOKEN) il server in esecuzione via WebSocket: ping, chat, progetti, consumi
  chiavi       controllo delle chiavi (età, esposte, nei log)
  backup       un backup vero in una cartella temporanea (database + memoria, senza progetti), cifrato con
               BACKUP_KEY, poi la prova di ripristino; controlla anche il permesso Drive dell'amministratore

Alla fine: tabella con esito, tempo e costo; il dettaglio in /data/collaudo-<data>.json. Niente di quello che fa
il collaudo finisce nei dati della famiglia (database temporaneo), tranne la prova "server", che usa l'utente del
token: meglio un utente dedicato in ALFRED_USERS (es. famiglia/collaudo).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

CTX = "Oggi: giovedì 10 dicembre 2026, ore 18:30 (Europe/Rome)\nProfilo: utente di collaudo."
RESULTS: list[dict] = []


def line(ok: bool | None, name: str, detail: str, secs: float) -> None:
    mark = {True: "\033[32m✓\033[0m", False: "\033[31m✗\033[0m", None: "\033[33m–\033[0m"}[ok]
    print(f" {mark} {name:<12} {secs:6.1f}s  {detail}")


async def step(name: str, fn, *a):
    t0 = time.perf_counter()
    try:
        ok, detail, extra = await fn(*a)
    except Exception as e:  # noqa: BLE001
        ok, detail, extra = False, f"{type(e).__name__}: {e}"[:300], {"traceback": traceback.format_exc()[-2000:]}
    secs = time.perf_counter() - t0
    line(ok, name, detail, secs)
    RESULTS.append({"step": name, "ok": ok, "detail": detail, "seconds": round(secs, 1), **(extra or {})})


# ---------------------------------------------------------------- prove

async def t_ambiente(settings):
    probs, notes = [], []
    if not os.getenv("GROQ_API_KEY"):
        probs.append("GROQ_API_KEY mancante")
    db = Path(settings.db_path)
    if not os.access(db.parent, os.W_OK):
        probs.append(f"{db.parent} non scrivibile")
    if settings.qdrant_url:
        import httpx
        h = {"api-key": os.getenv("QDRANT_API_KEY", "")} if os.getenv("QDRANT_API_KEY") else {}
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(settings.qdrant_url.rstrip("/") + "/collections", headers=h)
        if r.status_code != 200:
            probs.append(f"Qdrant risponde {r.status_code}")
        else:
            notes.append(f"Qdrant ok ({len(r.json().get('result', {}).get('collections', []))} collection)")
    else:
        notes.append("Qdrant non configurato (memoria disattivata)")
    from alfred_agents.body.capture import SEG_MODEL
    notes.append("segmentazione U²-Net presente" if Path(SEG_MODEL).exists() else "U²-Net assente (GrabCut)")
    return (not probs), "; ".join(probs or notes), {}


async def t_groq(brain):
    from langchain_core.messages import HumanMessage
    t0 = time.perf_counter()
    r1 = await brain.fast.ainvoke([HumanMessage("Rispondi solo: ok")])
    t1 = time.perf_counter() - t0
    reply = await brain.chat([HumanMessage("Ciao Alfred, in una frase: come stai?")], CTX)
    good = bool(str(r1.content).strip()) and len(reply) > 5
    return good, f"modello veloce {t1:.1f}s · risposta: «{reply[:60]}…»", {}


ROUTER_SET = [
    ("Ciao Alfred!", []), ("Che sezione di cavo per 3 kW a 25 metri?", ["elettrica"]),
    ("Fammi una scheda di allenamento per la massa", ["personal_trainer"]),
    ("Cosa ho in agenda domani?", ["agenda"]), ("Aggiungi il latte alla lista della spesa", ["spesa"]),
    ("Riprendi il progetto del bracciale per il battito cardiaco", ["officina"]),
    ("Che freccia ha una trave IPE 200 lunga 4 metri con 5 kN/m?", ["meccanica"]),
    ("Scrivimi una funzione Python che unisce intervalli sovrapposti, con i test", ["informatica"]),
    ("Come preparo 500 ml di tampone fosfato a pH 7,4?", ["biochimica"]),
    ("Piano alimentare da 2000 kcal", ["nutritionist"]),
    ("Com'è messo il server?", ["devops"]), ("Mostrami il mio corpo in 3D", ["personal_trainer"]),
]


async def t_router(brain):
    from langchain_core.messages import HumanMessage
    wrong = []
    cases = list(ROUTER_SET)
    learned = Path(brain.settings.db_path).parent / "router_seed_learned.jsonl"   # errori veri, dalla revisione
    if learned.exists():
        cases += [(d["text"], d["experts"]) for d in (json.loads(x) for x in
                  learned.read_text(encoding="utf-8").splitlines() if x.strip())][-20:]
    for text, exp in cases:
        r = await brain.route([HumanMessage(content=text)], CTX)
        got = sorted(a.expert for a in r.assignments)
        if not (got == sorted(exp) or (exp and set(exp) <= set(got))):
            wrong.append(f"«{text[:40]}» → {got or ['alfred']} (atteso {exp or ['alfred']})")
        await asyncio.sleep(0.3)
    n = len(cases)
    return len(wrong) <= max(1, n // 10), f"{n - len(wrong)}/{n} giusti" + (": " + " | ".join(wrong) if wrong else ""), \
        {"errori": wrong}


ENGINEERS = [
    ("meccanica", "Trave in acciaio appoggiata, IPE 200, luce 4 m, carico 5 kN/m: momento massimo e freccia?",
     ["10", "kN"]),
    ("elettrica", "Resistenza in serie per un LED blu (3,0 V, 20 mA) alimentato a 5 V: valore e serie E24?",
     ["100", "Ω"]),
    ("informatica", "Funzione Python che restituisce l'n-esimo numero di Fibonacci in O(n), con un test.",
     ["def "]),
    ("biochimica", "Quanti grammi di NaCl (58,44 g/mol) per 250 ml di soluzione 0,15 M?", ["2,19", "2.19"]),
]


async def t_ingegneri(brain):
    from alfred_agents.tools import Turn, current_turn
    out, bad = [], []
    for name, q, expect in ENGINEERS:
        if name not in brain.registry.experts:
            bad.append(f"{name}: skill assente")
            continue
        tok = current_turn.set(Turn(user_id="collaudo/collaudo", user_text=q))
        try:
            r = await brain.run_expert(name, q, [], CTX)
        finally:
            current_turn.reset(tok)
        hit = any(e in r.message for e in expect)
        tools = sum(1 for m in (r.trace or {}).get("messages", []) if m.get("type") == "tool")
        out.append(f"{r.label}: {'ok' if hit and not r.error else 'da guardare'} ({tools} strumenti)")
        if r.error or not hit:
            bad.append(f"{name}: {r.error or 'risposta senza ' + '/'.join(expect)}: «{r.message[:120]}»")
    return not bad, " · ".join(out), {"problemi": bad}


async def t_cad():
    from alfred_agents.cad.tools import _build_sync
    from alfred_agents.wearable import band_cad_script
    info = await asyncio.to_thread(_build_sync, band_cad_script({"pod": {"width": 20}, "strap": {"width": 24}}),
                                   "petg", "Collaudo", "bracciale")
    if "errore" in info:
        return False, f"build123d: {info['errore']}", {}
    f = info["_files"]
    need = {"modello.glb", "stampa.zip", "scheda_stampa.pdf", "assieme.step"}
    missing = need - set(f)
    return not missing, (f"{len(info['pezzi'])} pezzi, {info['massa_totale_g']} g, GLB {len(f['modello.glb']) // 1024} KB"
                         + (f"; mancano {missing}" if missing else "")), {}


async def t_corpo():
    from alfred_agents.body import capture
    from alfred_agents.body.synth import frames, seg
    fr = await asyncio.to_thread(frames, 20)
    seg_fn = None if Path(capture.SEG_MODEL).exists() else seg()     # con U²-Net prova anche la rete vera
    r = await asyncio.to_thread(capture.reconstruct, fr, 178, seg_fn)
    h = r["info"]["altezza_ricostruita_cm"]
    return abs(h - 178) < 4, f"altezza {h} cm, {r['info']['fotogrammi_del_giro']} fotogrammi, " \
                             f"vita {r['info']['circonferenze_sagoma_cm'].get('vita')} cm", {"info": r["info"]}


async def t_scoperta(settings, db):
    from alfred_agents.discovery.engine import DiscoveryStore, Evolution
    from alfred_agents.discovery.problems import registry as problems
    from alfred_agents.discovery.runner import make_llm
    store = DiscoveryStore(db)
    await store.setup()
    pb = problems()["cerchi"]
    params = pb.clean_params(None)
    rid = await store.create("collaudo/collaudo", "cerchi", params, None, 6, None)
    evo = Evolution(pb, params, make_llm(settings), store, rid, iterations=6, parallel=2, max_hours=0.1, patience=6)
    reason = await evo.run()
    run = await store.get("collaudo/collaudo", rid)
    best, start = run.get("best_score"), run.get("initial_score")
    ok = best is not None and evo.llm_errors < 4
    return ok, f"{reason}; punteggio {start} → {best}, errori del modello {evo.llm_errors}", {}


async def t_server(token: str):
    try:
        import websockets
    except ImportError:
        return None, "libreria websockets assente", {}
    port = os.getenv("PORT", "8088")
    url = os.getenv("COLLAUDO_URL", f"ws://127.0.0.1:{port}/ws/agent")
    got: dict[str, dict] = {}

    headers = {"Authorization": f"Bearer {token}"}
    try:   # websockets ≥ 14 usa additional_headers, le versioni vecchie extra_headers
        conn = websockets.connect(url, additional_headers=headers, max_size=8 * 1024 * 1024, open_timeout=10)
    except TypeError:
        conn = websockets.connect(url, extra_headers=headers, max_size=8 * 1024 * 1024, open_timeout=10)
    async with conn as ws:
        async def send(t, payload=None, mid=None):
            await ws.send(json.dumps({"type": t, "id": mid or f"collaudo-{t}-{time.time()}",
                                      "ts": int(time.time() * 1000), "payload": payload or {}}))

        async def wait(types, timeout):
            end = time.time() + timeout
            while time.time() < end:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=max(0.1, end - time.time())))
                if msg["type"] in types:
                    return msg
            raise TimeoutError(f"nessun {types}")
        checks = [("ping", "ping", None, {"pong"}, 10),
                  ("chat", "chat.message", {"text": "Collaudo: rispondi solo «ok»."}, {"chat.reply"}, 120),
                  ("projects", "projects.request", None, {"projects.data"}, 20),
                  ("usage", "usage.request", {"days": 1}, {"usage.data"}, 20)]
        missing = []
        for key, t, payload, want, timeout in checks:
            await send(t, payload)
            try:
                got[key] = await wait(want | {"error"}, timeout)
                if got[key]["type"] == "error":
                    missing.append(f"{key}: {got[key]['payload'].get('message', 'errore')}")
            except (TimeoutError, asyncio.TimeoutError):
                missing.append(f"{key}: nessuna risposta in {timeout}s")
    reply = (got.get("chat") or {}).get("payload", {}).get("text", "")
    n_proj = len((got.get("projects") or {}).get("payload", {}).get("projects", []) or [])
    cost = (got.get("usage") or {}).get("payload", {}).get("total", 0) or 0
    ok = not missing
    if missing:
        return ok, "; ".join(missing), {}
    return ok, f"chat «{reply[:40]}», {n_proj} progetti, consumi di oggi {cost:.3f} $", {}


async def t_chiavi(db):
    from alfred_agents.secrets_audit import SecretsAudit, report_text
    a = SecretsAudit(db)
    await a.setup()
    r = await a.report()
    due = [k["label"] for k in r["keys"] if k["due"]]
    print("\n" + report_text(r) + "\n")
    return (not due) or None, (f"{len(r['keys'])} chiavi; da cambiare: {', '.join(due)}" if due
                               else f"{len(r['keys'])} chiavi, nessuna da cambiare"), {}


DOMAIN_SET = [
    ("agenda", "Cosa ho in calendario giovedì?"), ("comunicazioni", "Ho mail nuove con allegati?"),
    ("briefing", "Ultime notizie di economia"), ("nutritionist", "Ho mangiato una pizza ieri sera, va bene?"),
    ("personal_trainer", "Oggi niente palestra, sposta l'allenamento"), ("cuoco", "Cosa cucino stasera con le zucchine?"),
    ("spesa", "Aggiungi il caffè alla lista della spesa"), ("casa", "Quando va fatta la revisione della caldaia?"),
    ("finanze", "Quanto ho speso questo mese?"), ("pratiche", "Come si disdice il contratto della palestra?"),
    ("concierge", "Trovami un ristorante giapponese per sabato"), ("viaggi", "Cercami un volo per Barcellona a maggio"),
    ("istruzione", "Ripassiamo l'inglese"), ("meccanica", "Verifica dei bulloni M8 di una staffa a sbalzo"),
    ("elettrica", "Che resistenza metto per un LED rosso a 5 V?"),
    ("informatica", "Rivedi questa funzione Python che cerca i duplicati"),
    ("biochimica", "Preparami 1 L di tampone Tris 50 mM a pH 7,5"), ("devops", "Il sito non si apre, è giù?"),
    ("officina", "Riprendi il progetto degli occhiali con display"),
]


async def t_domini(brain):
    """Il router da solo e con le reti di sicurezza: quanti domini arrivano all'esperto giusto."""
    from langchain_core.messages import HumanMessage
    raw_ok = full_ok = 0
    wrong = []
    for exp, text in DOMAIN_SET:
        h = [HumanMessage(content=text)]
        raw = await brain._route_inner(h, CTX, h[-1])
        full = await brain.route(h, CTX)
        raw_ok += exp in {a.expert for a in raw.assignments}
        got = {a.expert for a in full.assignments}
        full_ok += exp in got
        if exp not in got:
            wrong.append(f"{exp}: «{text[:35]}» → {sorted(got) or ['alfred']}")
        await asyncio.sleep(0.3)
    n = len(DOMAIN_SET)
    detail = f"router da solo {raw_ok}/{n}, con le reti {full_ok}/{n}" + (" · " + "; ".join(wrong) if wrong else "")
    return full_ok == n, detail, {"wrong": wrong, "raw_ok": raw_ok, "full_ok": full_ok}


async def t_backup(settings):
    """Backup vero (senza progetti) in una cartella temporanea, cifrato, poi la prova di ripristino."""
    import shutil
    from alfred_agents import backup as bk
    data = Path(settings.db_path).parent
    tmp = Path(tempfile.mkdtemp(prefix="collaudo-backup-"))
    try:
        b = bk.Backup(bk.Sources(data, bk.find_databases(data, [settings.db_path, settings.checkpoint_db]), None,
                                 settings.qdrant_url, settings.qdrant_api_key),
                      tmp, os.getenv("BACKUP_KEY") or None, tz=settings.timezone)
        res = await b.run("collaudo")
        if not res["ok"]:
            return False, f"backup non riuscito: {res['error']}", {}
        v = await b.verify()
        notes = [f"{res['size'] / 1e6:.1f} MB, {res['db']} database, {res['qdrant']} collection",
                 "cifrato" if os.getenv("BACKUP_KEY") else "NON cifrato (manca BACKUP_KEY)",
                 f"ripristino {'ok' if v['ok'] else 'FALLITO'}: {v['message']}"]
        admin = os.getenv("BACKUP_GOOGLE_USER", "").replace("/", "_", 1) or \
            next(iter(sorted(a.replace("/", "_", 1) for a in os.getenv("DEVOPS_ADMINS", "").split(",") if a)), "")
        if admin:
            from alfred_google import DRIVE_SCOPE, GoogleAuth, GoogleConfig
            from alfred_agents.store import Store
            st = await Store(settings.db_path).open()
            try:
                ga = GoogleAuth(GoogleConfig(), st.db)
                notes.append("Drive: permesso ok" if await ga.has_scope(admin, DRIVE_SCOPE)
                             else f"Drive: {admin} deve ricollegare Google dall'app")
                await ga.aclose()
            finally:
                await st.close()
        return v["ok"] and bool(os.getenv("BACKUP_KEY")), " · ".join(notes), {}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- main

async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rapido", action="store_true", help="salta la missione di scoperta")
    ap.add_argument("--solo", help="una sola prova: ambiente, groq, router, ingegneri, cad, corpo, scoperta, "
                                   "server, chiavi, domini, backup")
    args = ap.parse_args()

    from alfred_agents import usage
    from alfred_agents.brain import GroqBrain
    from alfred_agents.config import Settings
    from alfred_agents.skills import SkillRegistry
    from alfred_agents.store import Store
    from alfred_agents.tools import build_tools

    settings = Settings()
    tmp = tempfile.mkdtemp(prefix="collaudo-")
    store = await Store(str(Path(tmp) / "collaudo.db")).open()
    await usage.METER.setup(store.db)           # il costo del collaudo si misura a parte, non nei consumi veri
    registry = SkillRegistry(settings.skills_dir)
    brain = GroqBrain(settings, registry, build_tools(registry))

    plan = [("ambiente", t_ambiente, settings), ("groq", t_groq, brain), ("router", t_router, brain),
            ("domini", t_domini, brain),
            ("ingegneri", t_ingegneri, brain), ("cad", t_cad), ("corpo", t_corpo)]
    if not args.rapido:
        plan.append(("scoperta", t_scoperta, settings, store.db))
    token = os.getenv("COLLAUDO_TOKEN", "")
    if token:
        plan.append(("server", t_server, token))
    plan.append(("chiavi", t_chiavi, store.db))
    plan.append(("backup", t_backup, settings))
    if args.solo:
        plan = [p for p in plan if p[0] == args.solo]

    print(f"Collaudo di Alfred · {datetime.now():%d/%m/%Y %H:%M} · modello {settings.model} · "
          f"router {settings.fast_model}\n")
    for name, fn, *a in plan:
        await step(name, fn, *a)
    if not token and not args.solo:
        line(None, "server", "saltato: imposta COLLAUDO_TOKEN (token di un utente di collaudo) per provarlo", 0)

    rep = await usage.METER.report(1)
    failed = [r for r in RESULTS if r["ok"] is False]
    print(f"\nEsito: {len(RESULTS) - len(failed)}/{len(RESULTS)} ok · costo del collaudo {rep['total']:.4f} $ "
          f"({rep['calls']} chiamate ai modelli)")
    out = Path(os.getenv("COLLAUDO_DIR", str(Path(settings.db_path).parent))) / f"collaudo-{datetime.now():%Y%m%d-%H%M}.json"
    try:
        out.write_text(json.dumps({"date": datetime.now().isoformat(), "results": RESULTS, "usage": rep},
                                  ensure_ascii=False, indent=1))
        print(f"Dettaglio: {out}")
    except OSError:
        pass
    await store.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
