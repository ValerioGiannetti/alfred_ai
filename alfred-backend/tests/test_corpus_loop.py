"""Servizio del corpus (scripts/corpus_update.py --loop): giro solo di notte, un tentativo per notte."""
from __future__ import annotations

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "corpus_update", Path(__file__).resolve().parents[1] / "scripts" / "corpus_update.py")
cu = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cu)

WEEK = 7 * 86400


def test_fascia_oraria():
    assert [h for h in range(24) if cu.in_hours(h, "2-6")] == [2, 3, 4, 5]
    assert [h for h in range(24) if cu.in_hours(h, "22-2")] == [0, 1, 22, 23]
    assert all(cu.in_hours(h, "") for h in range(24)) and all(cu.in_hours(h, "0-24") for h in range(24))
    assert cu.in_hours(13, "boh")          # valore storto: non blocca il servizio


def test_quando_parte():
    now = 100 * 86400.0
    assert cu.due(now, 3, last_ok=0, last_try=0, every=WEEK, hours="2-6")
    assert not cu.due(now, 13, last_ok=0, last_try=0, every=WEEK, hours="2-6")            # di giorno no
    assert not cu.due(now, 3, last_ok=now - 86400, last_try=0, every=WEEK, hours="2-6")   # fatto ieri
    # fallito stanotte un'ora fa (es. memoria): non riprova subito, ma la notte dopo sì
    assert not cu.due(now, 3, last_ok=0, last_try=now - 3600, every=WEEK, hours="2-6")
    assert cu.due(now + 86400, 3, last_ok=0, last_try=now - 3600, every=WEEK, hours="2-6")
