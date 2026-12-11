"""Scansione del corpo: foto (fronte e lato) + misure → analisi della foto, composizione corporea, obiettivi, avatar
3D di oggi e dell'obiettivo, confronto con la scansione precedente.

La foto la legge lo stesso modello che legge le foto del cibo (VISION_PROVIDER), con istruzioni rigide: solo
osservazioni tecniche da allenatore (distribuzione del grasso, sviluppo muscolare per zona, postura), un
intervallo di grasso stimato a occhio, nessun giudizio estetico. I numeri veri li fanno le misure (assess.py).
"""
from __future__ import annotations

import base64
import io
import time
import json
import logging

from . import avatar
from .assess import Measures, assess

log = logging.getLogger(__name__)

VISION_PROMPT = (
    "Sei un preparatore atletico esperto. Ricevi foto del corpo di un adulto (fronte e/o lato) per una valutazione "
    "tecnica di allenamento. Rispondi SOLO con un oggetto JSON con queste chiavi:\n"
    '{"foto_utilizzabile": true/false, "motivo_se_non_utilizzabile": "", '
    '"grasso_stimato_percento": [minimo, massimo], '
    '"distribuzione_grasso": "addome | fianchi e glutei | uniforme | …", '
    '"sviluppo_muscolare": {"spalle": "scarso|medio|buono", "petto": "…", "braccia": "…", "dorso": "…", '
    '"addome": "…", "gambe": "…"}, '
    '"postura": ["osservazioni brevi, es. spalle in avanti, bacino in antiversione"], '
    '"priorita_allenamento": ["2-4 priorità concrete"], "affidabilita": "bassa|media|alta"}\n'
    "Regole: descrizione neutra e tecnica, niente giudizi estetici o commenti sull'aspetto; la stima del grasso "
    "è un intervallo largo (es. [18, 24]) perché a occhio l'errore è grande; se la foto non mostra il corpo "
    "(vestiti larghi, inquadratura, luce) foto_utilizzabile=false. Non identificare la persona.")


def make_body_vision(food_cfg):
    """Il client della visione del cibo, riusato con un altro prompt (stesso provider e modello)."""
    from alfred_food.vision import _make_one
    order = [food_cfg.provider] + ([food_cfg.fallback] if food_cfg.fallback and food_cfg.fallback != food_cfg.provider
                                   else [])
    clients = []
    for name in order:
        try:
            v = _make_one(food_cfg, name)
        except Exception as e:  # noqa: BLE001
            log.warning("Visione '%s' non disponibile per la scansione del corpo: %s", name, e)
            continue
        if hasattr(v, "client") and hasattr(v, "model"):
            clients.append(v)
    if not clients:
        return None

    async def analyze(images: list[tuple[str, str]]) -> dict | None:
        content = [{"type": "text", "text": VISION_PROMPT}]
        for b64, mime in images[:2]:
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        for v in clients:
            try:
                kw = {"model": v.model, "messages": [{"role": "user", "content": content}],
                      "response_format": {"type": "json_object"}}
                if getattr(v, "extra_body", None):
                    kw["extra_body"] = v.extra_body
                resp = await v.client.chat.completions.create(**kw)
                data = json.loads(resp.choices[0].message.content or "{}")
                return clean_vision(data)
            except Exception as e:  # noqa: BLE001
                log.warning("Scansione del corpo: visione %s fallita (%s)", getattr(v, "label", "?"), str(e)[:200])
        return None
    return analyze


def clean_vision(d: dict) -> dict:
    out = {"foto_utilizzabile": bool(d.get("foto_utilizzabile", True)),
           "motivo": str(d.get("motivo_se_non_utilizzabile") or "")[:200]}
    r = d.get("grasso_stimato_percento")
    try:
        lo, hi = float(r[0]), float(r[1])
        if 3 <= lo <= hi <= 60:
            out["grasso_stimato_percento"] = [lo, hi]
    except (TypeError, ValueError, IndexError):
        pass
    for k in ("distribuzione_grasso", "affidabilita"):
        if d.get(k):
            out[k] = str(d[k])[:120]
    if isinstance(d.get("sviluppo_muscolare"), dict):
        out["sviluppo_muscolare"] = {str(k)[:20]: str(v)[:30] for k, v in list(d["sviluppo_muscolare"].items())[:8]}
    for k in ("postura", "priorita_allenamento"):
        if isinstance(d.get(k), list):
            out[k] = [str(x)[:160] for x in d[k][:5]]
    return out


def shrink_jpeg(b64: str, max_side: int = 1280) -> tuple[bytes, str]:
    """Foto ridotta (lato lungo 1280) e senza metadati EXIF (niente posizione GPS né modello del telefono)."""
    from PIL import Image, ImageOps
    raw = base64.b64decode(b64)
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    data = buf.getvalue()
    return data, base64.b64encode(data).decode()


def run_scan(m: Measures, vision: dict | None, previous: dict | None) -> tuple[dict, dict[str, bytes]]:
    """Calcoli, avatar e confronto (sincrono: si chiama in un thread)."""
    if vision and vision.get("grasso_stimato_percento"):
        m.visual_bf = tuple(vision["grasso_stimato_percento"])
    res = assess(m)
    bf = res["grasso_percento"]
    c_now = avatar.circumferences(m.sex, m.height_cm, m.weight_kg, bf, m.waist_cm, m.neck_cm, m.hip_cm)
    plan = res["piano"]
    fat_lost = plan.get("grasso_da_perdere_kg", 0.0) or 0.0
    muscle = plan.get("muscolo_in_6_mesi_kg") or plan.get("muscolo_possibile_nel_frattempo_kg") or \
        (plan.get("muscolo_al_mese_kg", 0) * 6)
    c_target = avatar.target_circumferences(c_now, fat_lost, muscle, m.sex)
    now_mesh = avatar.body_mesh(m.height_cm, c_now, m.sex)
    tgt_mesh = avatar.body_mesh(m.height_cm, c_target, m.sex)
    notes = [f"grasso {bf:g}%" + (f" → {plan['grasso_obiettivo_percento']:g}%" if plan.get("grasso_obiettivo_percento")
                                   else "")]
    if fat_lost:
        notes.append(f"−{fat_lost:g} kg di grasso")
    if muscle:
        notes.append(f"+{muscle:g} kg di muscolo")
    if plan.get("settimane_stimate"):
        notes.append(f"circa {plan['settimane_stimate']} settimane")
    res["circonferenze_cm"] = {"oggi": c_now, "obiettivo": c_target}
    if previous:
        p = previous["result"]
        pm = previous["measures"]
        res["rispetto_alla_scansione_precedente"] = {
            "giorni": round((time.time() * 1000 - previous.get("created", time.time() * 1000)) / 86_400_000),
            "peso_kg": round(m.weight_kg - pm.get("weight_kg", m.weight_kg), 1),
            "grasso_percento": round(bf - p.get("grasso_percento", bf), 1),
            "massa_magra_kg": round(res["massa_magra_kg"] - p.get("massa_magra_kg", res["massa_magra_kg"]), 1),
            "vita_cm": round((m.waist_cm or 0) - (pm.get("waist_cm") or m.waist_cm or 0), 1)}
    files = {"avatar_oggi.glb": avatar.glb(now_mesh, (90, 200, 255)),
             "avatar_obiettivo.glb": avatar.glb(tgt_mesh, (90, 255, 200)),
             "confronto.png": avatar.compare_png(now_mesh, tgt_mesh, notes=notes)}
    return res, files


def summary(res: dict, vision: dict | None) -> str:
    p = res["piano"]
    lines = [f"Grasso {res['grasso_percento']:g}% (massa grassa {res['massa_grassa_kg']:g} kg, magra "
             f"{res['massa_magra_kg']:g} kg), BMI {res['bmi']:g}, fabbisogno ~{res['fabbisogno_kcal']} kcal."]
    if p["obiettivo"] == "dimagrire" or p.get("grasso_da_perdere_kg"):
        lines.append(f"Obiettivo {p.get('grasso_obiettivo_percento')}%: −{p.get('grasso_da_perdere_kg')} kg di grasso, "
                     f"{p.get('calorie_giorno')} kcal e {p.get('proteine_g_giorno')} g di proteine al giorno, circa "
                     f"{p.get('settimane_stimate')} settimane.")
    elif p["obiettivo"] == "massa":
        lines.append(f"Massa: +{p.get('muscolo_al_mese_kg')} kg di muscolo al mese (circa {p.get('muscolo_in_6_mesi_kg')} "
                     f"kg in 6 mesi), {p.get('calorie_giorno')} kcal e {p.get('proteine_g_giorno')} g di proteine.")
    else:
        lines.append(f"{p['obiettivo'].capitalize()}: {p.get('calorie_giorno')} kcal e {p.get('proteine_g_giorno')} g "
                     f"di proteine al giorno.")
    if vision and vision.get("priorita_allenamento"):
        lines.append("Priorità dalla foto: " + "; ".join(vision["priorita_allenamento"][:3]) + ".")
    for a in res.get("avvisi", []):
        lines.append(f"⚠ {a}")
    d = res.get("rispetto_alla_scansione_precedente")
    if d:
        lines.append(f"Dall'ultima scansione: peso {d['peso_kg']:+g} kg, grasso {d['grasso_percento']:+g} punti, "
                     f"massa magra {d['massa_magra_kg']:+g} kg, vita {d['vita_cm']:+g} cm.")
    return "\n".join(lines)


def real_avatar_files(recon: dict, res: dict) -> dict[str, bytes]:
    """Avatar ricostruito dal video (oggi) e lo stesso corpo portato all'obiettivo con i rapporti del manichino."""
    from . import capture
    c = res.get("circonferenze_cm") or {}
    mesh, colors = recon["mesh"], recon["colors"]
    files = {"avatar_reale.glb": capture.glb_colored(mesh, colors)}
    if c.get("oggi") and c.get("obiettivo"):
        files["avatar_reale_obiettivo.glb"] = capture.glb_colored(
            capture.morph_to_target(mesh, c["oggi"], c["obiettivo"]), colors)
    res["scansione_3d"] = recon["info"]
    return files
