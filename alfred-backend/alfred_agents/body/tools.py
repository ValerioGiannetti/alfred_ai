"""Tool per Personal Trainer e Nutrizionista: le scansioni del corpo dell'utente (solo numeri e osservazioni)."""
from __future__ import annotations

import json
from datetime import datetime

from langchain_core.tools import tool

from ..tools import _turn

_store = None


def configure(store) -> None:
    global _store
    _store = store


@tool
async def body_scans(limit: int = 3) -> str:
    """Le ultime scansioni del corpo dell'utente (fatte dall'app con foto e misure): grasso %, massa magra e
    grassa, fabbisogno, obiettivo con calorie e proteine, osservazioni sulla foto (sviluppo muscolare, postura,
    priorità), confronto con la precedente. Usale per programmi e consigli; i numeri sono già calcolati."""
    if _store is None:
        return "Scansioni del corpo non disponibili."
    rows = await _store.list(_turn().user_id, max(1, min(limit, 6)))
    if not rows:
        return ("Nessuna scansione del corpo: l'utente può farla dall'app (sezione Corpo: due foto e le misure di "
                "vita, collo e fianchi).")
    out = []
    for r in rows:
        res = dict(r["result"])
        res.pop("circonferenze_cm", None)
        out.append({"data": datetime.fromtimestamp(r["created"] / 1000).strftime("%d/%m/%Y"),
                    "misure": r["measures"], "risultato": res, "foto": r.get("vision")})
    return json.dumps(out, ensure_ascii=False)
