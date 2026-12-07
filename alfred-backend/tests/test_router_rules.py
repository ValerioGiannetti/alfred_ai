"""Coerenza del routing senza chiamare il modello: nomi negli esempi, enum dello schema, casi di prova."""
from __future__ import annotations

import re
import sys
from pathlib import Path

from alfred_agents.brain import route_model
from alfred_agents.skills import SkillRegistry

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))


def test_esempi_e_casi_usano_solo_esperti_esistenti():
    from router_cases import CASES
    reg = SkillRegistry(ROOT / "skills")
    names = set(reg.experts)
    prompt = reg.orchestrator.prompt
    examples = prompt.split("Esempi per esperto", 1)[1].split("Casi di confine", 1)[0]
    listed = set(re.findall(r"^\s+- (\w+):", examples, re.M))
    assert listed == names, ("esempi mancanti o nomi sbagliati", names ^ listed)
    border = prompt.split("Casi di confine", 1)[1].split("- **Combinazioni**", 1)[0]
    targets = {w for w in re.findall(r"→ ([a-z_]+)", border) if w != "rispondi"}
    assert targets <= names, targets - names
    for c in CASES:
        for group in [c["exp"], *c.get("alt", [])]:
            assert set(group) <= names, (c["text"], group)
    assert len(CASES) >= 70


def test_schema_del_router():
    reg = SkillRegistry(ROOT / "skills")
    m = route_model(list(reg.experts), {n: s.label for n, s in reg.experts.items()})
    props = m.model_json_schema()["$defs"]["Assignment"]["properties"]
    assert all(n in props["expert"]["description"] for n in reg.experts)   # elenco nella descrizione
    r = m.model_validate({"assignments": [
        {"expert": "Tutor", "task": "x"}, {"expert": "Personal Trainer", "task": "y"},
        {"expert": "comunicaciones", "task": "z"},          # refuso visto davvero (spagnolo)
        {"expert": "devops", "token": "practiko"},           # task dimenticato, campo inventato
        {"expert": "meteo", "task": "?"},                    # irriconoscibile: lo scarta il router
    ]})
    assert [a.expert for a in r.assignments] == ["istruzione", "personal_trainer", "comunicazioni", "devops", "meteo"]
    assert r.assignments[3].task == ""


def test_saluti_e_memoria_senza_router():
    from alfred_agents.brain import needs_no_expert
    for t in ["Grazie mille, perfetto", "Ciao Alfred!", "ok grazie", "Buongiorno", "Cosa ricordi di me?",
              "che cosa sai di me", "Perfetto, a dopo 👍", "va bene, grazie!"]:
        assert needs_no_expert(t), t
    for t in ["Grazie, spostalo a domani", "Ciao Alfred, cosa ho oggi in agenda?", "ok prenota",
              "Trovami un ristorante giapponese a Roma per stasera", "grazie, aggiungi il latte alla spesa",
              "Cosa ricordi del mio piano?", "Buongiorno, com'è il meteo?"]:
        assert not needs_no_expert(t), t
