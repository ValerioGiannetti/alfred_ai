"""Tool del laboratorio 3D dell'Officina: modelli parametrici build123d salvati nel progetto.

Un modello = uno script (i parametri in cima, `result` in fondo). cad_build lo esegue in isolamento, controlla
geometria, interferenze e stampabilità, fa la tavola PNG e il GLB per il visore 3D dell'app, e salva tutto nel
progetto (cartella cad/<nome>/ sul server). Per modificarlo: cad_read, cambia lo script, cad_build con lo stesso
nome (nuova versione).
"""
from __future__ import annotations

import asyncio
import logging
import shutil

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .. import projects as pj
from ..project_files import slug
from ..tools import _turn
from . import engine, render

log = logging.getLogger(__name__)
_LOCK = asyncio.Semaphore(1)      # un modello alla volta: il calcolo usa CPU e memoria


def _build_sync(code: str, material: str, title: str, subtitle: str) -> dict:
    work = engine.new_workdir()
    try:
        info = engine.run(code, work)
        if "errore" in info:
            return info
        meshes = render.load_meshes(work, info["pezzi"])
        info.update(render.analyze(meshes, material))
        files = {"modello.py": code.encode(), "assieme.step": (work / "assieme.step").read_bytes()}
        for p in info["pezzi"]:
            files[f"{p['file']}.stl"] = (work / f"{p['file']}.stl").read_bytes()
        files["tavola.png"] = render.sheet(meshes, title, subtitle, info)
        files["modello.glb"] = render.glb(meshes)
        try:   # pacchetto per il negozio di stampa: STL orientati, 3MF, scheda PDF
            from . import printpack
            files.update(printpack.build(meshes, info, title, subtitle, files))
        except Exception:  # noqa: BLE001 - il modello resta valido anche senza pacchetto
            log.exception("Pacchetto di stampa non creato")
        info["_files"] = files
        return info
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _summary(info: dict) -> str:
    lines = []
    for p in info["pezzi"]:
        st = p.get("stampa") or {}
        lines.append(f"- {p['nome']}: {p['ingombro_mm'][0]}×{p['ingombro_mm'][1]}×{p['ingombro_mm'][2]} mm, "
                     f"volume {p['volume_mm3']:.0f} mm³, {p['massa_g']} g, {'valido' if p['valido'] else 'NON VALIDO'}"
                     f", solidi {p['solidi']}, stampa consigliata {st.get('orientamento_consigliato')} "
                     f"(sbalzi {st.get('sbalzi_percento')}%)")
    size = info.get("ingombro_totale_mm")
    if size:
        lines.append(f"Ingombro totale {size[0]} × {size[1]} × {size[2]} mm, massa {info['massa_totale_g']} g "
                     f"({info['materiale']}).")
    for it in info.get("interferenze", []):
        lines.append(f"ATTENZIONE interferenza: {it['pezzi'][0]} e {it['pezzi'][1]} si compenetrano per "
                     f"{it['volume_mm3']} mm³ (correggi posizioni o misure, a meno che non sia voluto)")
    for a in info.get("avvisi", []):
        lines.append(f"Avviso: {a}")
    if any(p["solidi"] > 1 for p in info["pezzi"]):
        lines.append("Avviso: un pezzo ha più solidi separati: forse un'operazione non si è unita al resto.")
    if info.get("output"):
        lines.append("print dello script: " + info["output"].strip()[-400:])
    lines.append("Pacchetto per il negozio di stampa 3D pronto: stampa.zip (STL già orientati, 3MF, scheda) e "
                 "scheda_stampa.pdf, condivisibili dall'app (visore del modello → condividi).")
    return "\n".join(lines)


class CadInput(BaseModel):
    project_id: int
    name: str = Field(description="Nome breve del modello, es. 'capsula' o 'staffa-motore': stesso nome = nuova "
                                  "versione")
    title: str = Field(description="Titolo leggibile, es. 'Capsula Pulse — guscio e fondo'")
    code: str = Field(description="Script build123d: parametri in mm in cima, `result` = pezzo, lista o dizionario "
                                  "{'nome': pezzo}; facoltativo `colors` = {'nome': '#RRGGBB'}")
    material: str = Field(default="pla", description="pla, petg, abs, asa, tpu, nylon, resina, alluminio, acciaio…")


# avviso in diretta all'app (impostato all'avvio): async (user_id, payload) -> None
_progress = None


def configure_progress(fn) -> None:
    global _progress
    _progress = fn


async def _notify(uid: str, payload: dict) -> None:
    if _progress is None:
        return
    try:
        await _progress(uid, payload)
    except Exception:  # noqa: BLE001 - l'avviso non deve mai fermare la costruzione
        log.debug("Avviso di costruzione non inviato", exc_info=True)


@tool(args_schema=CadInput)
async def cad_build(project_id: int, name: str, title: str, code: str, material: str = "pla") -> str:
    """Costruisce un modello 3D vero (build123d) e lo salva nel progetto: STEP, STL per pezzo, tavola con le viste,
    visore 3D nell'app. Controlla validità, interferenze tra pezzi, massa e stampabilità. Se lo script ha errori te
    li dice con la riga: correggi e riprova."""
    if pj._projects is None:
        return "Officina non disponibile."
    uid = _turn().user_id
    p = await pj._projects.get(uid, project_id)
    if p is None:
        return "Progetto non trovato."
    name = slug(name, "modello")[:40]
    title = (title or name).strip()[:100]
    base = {"projectId": project_id, "projectTitle": p["title"], "name": name, "title": title}
    await _notify(uid, {**base, "stage": "building"})
    async with _LOCK:
        info = await asyncio.to_thread(_build_sync, code, material, title, f"{p['title']} · {material.upper()}")
    if "errore" in info:
        await _notify(uid, {**base, "stage": "failed", "error": str(info["errore"])[:200]})
        where = f" (riga {info['riga']})" if info.get("riga") else ""
        out = info.get("output", "").strip()
        return (f"Modello NON costruito{where}: {info['errore']}"
                + (f"\nprint prima dell'errore: {out[-300:]}" if out else "")
                + "\nCorreggi lo script e riprova (stesso nome).")
    files = info.pop("_files")
    cid, version, same = await pj._projects.save_cad(uid, project_id, name, title, code, material, info, files)
    pj._changed()
    await _notify(uid, {**base, "stage": "done", "cadId": cid, "version": version,
                        "parts": [x["nome"] for x in info.get("pezzi", [])]})
    where = ""
    if pj._projects.files is not None:
        where = f"\nFile sul server: progetti/{pj._projects.files.relpath(uid, p, f'cad/{name}')}/"
    warn = "\nATTENZIONE: lo script è identico alla versione precedente." if same else ""
    return (f"Modello 3D salvato (cad_id={cid}, versione {version}): si vede in 3D nell'app, nel progetto.\n"
            + _summary(info) + where + warn)


@tool
async def cad_read(project_id: int, name: str | None = None) -> str:
    """Lo script di un modello 3D del progetto (per modificarlo e ricostruirlo con cad_build, stesso nome) e le
    sue proprietà. Senza nome: l'elenco dei modelli."""
    if pj._projects is None:
        return "Officina non disponibile."
    uid = _turn().user_id
    if not name:
        p = await pj._projects.get(uid, project_id)
        if p is None:
            return "Progetto non trovato."
        if not p.get("cad"):
            return "Nessun modello 3D in questo progetto."
        return "\n".join(f"{m['name']} · {m['title']} · v{m['version']} · {m['material']}" for m in p["cad"])
    m = await pj._projects.cad(uid, pid=project_id, name=slug(name, "modello")[:40])
    if m is None:
        return "Modello non trovato: chiedi l'elenco con cad_read senza nome."
    return (f"{m['name']} · {m['title']} · v{m['version']} · {m['material']}\n{_summary(m['info'])}\n\n"
            f"```python\n{m['code']}\n```")


@tool
async def cad_from_drawing(project_id: int, drawing_id: int | None = None, material: str = "petg") -> str:
    """Dal disegno al modello 3D (e all'ologramma nell'app) per i progetti che hanno solo i disegni. Con il design
    del prodotto di un bracciale costruisce subito capsula, fondo con le finestre dei sensori e cinturino, con le
    stesse misure. Per gli altri disegni restituisce le misure da usare per scrivere tu lo script con cad_build."""
    import json as _json
    if pj._projects is None:
        return "Officina non disponibile."
    uid = _turn().user_id
    p = await pj._projects.get(uid, project_id)
    if p is None:
        return "Progetto non trovato."
    ds = p.get("drawings") or []
    d = next((x for x in ds if x["id"] == drawing_id), None) if drawing_id else \
        next((x for x in ds if x["kind"] == "prodotto"), None) or next((x for x in ds if x["kind"] == "vista"), None)
    if d is None:
        return "Nessun disegno da cui partire: fai prima il design del prodotto o una vista quotata."
    try:
        spec = _json.loads(d["spec"]) if isinstance(d["spec"], str) else dict(d["spec"])
    except (TypeError, ValueError):
        spec = {}
    if str(spec.get("template") or "").lower() in ("bracciale", "band", "fascia"):
        from ..wearable import band_cad_script
        return await cad_build.ainvoke({"project_id": project_id, "name": "bracciale",
                                        "title": f"{p['title']} — capsula, fondo e cinturino",
                                        "code": band_cad_script(spec), "material": material})
    return (f"Il disegno «{d['title']}» ({d['kind']}) non ha un modello automatico: scrivi lo script con cad_build "
            f"usando queste misure (mm), pezzi separati e stampabili:\n"
            + _json.dumps(spec, ensure_ascii=False)[:3000])


from ..pcb import project_pcb  # noqa: E402  (circuito stampato KiCad dallo schema dei collegamenti)

CAD_TOOLS = [cad_build, cad_read, cad_from_drawing, project_pcb]
