"""Percorso completo di Brain.route con un router finto: le risposte vere viste nei log di Groq."""
from __future__ import annotations

import logging
from pathlib import Path

import pytest
from langchain_core.messages import HumanMessage

from alfred_agents.brain import GroqBrain, route_model
from alfred_agents.skills import SkillRegistry

ROOT = Path(__file__).resolve().parent.parent
REG = SkillRegistry(ROOT / "skills")
MODEL = route_model(list(REG.experts), {n: s.label for n, s in REG.experts.items()})


class FakeRouter:
    """Restituisce in ordine le risposte preparate; un'eccezione nella lista viene sollevata."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    async def ainvoke(self, msgs):
        self.calls += 1
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return MODEL.model_validate({"assignments": a})   # qualunque forma: la sistema lo schema


def brain(router) -> GroqBrain:
    b = object.__new__(GroqBrain)
    b.registry, b.router, b.labels = REG, router, {}
    b.agents = {n: object() for n in REG.experts}
    return b


async def route(router, text="Preparami dieta e allenamento: mi alleno lun mer ven alle 18"):
    r = await brain(router).route([HumanMessage(content=text)], "## Contesto\nprova")
    return [(a.expert, a.task) for a in r.assignments]


async def test_risposta_normale_una_sola_chiamata():
    fr = FakeRouter([{"expert": "nutritionist", "task": "dieta"}, {"expert": "personal_trainer", "task": "scheda"}])
    assert await route(fr) == [("nutritionist", "dieta"), ("personal_trainer", "scheda")]
    assert fr.calls == 1


async def test_refuso_corretto_senza_altre_chiamate():
    fr = FakeRouter([{"expert": "comunicaciones", "task": "newsletter"}])
    assert await route(fr, "Quali newsletter non leggo mai?") == [("comunicazioni", "newsletter")]
    assert fr.calls == 1


async def test_task_dimenticato_diventa_la_richiesta():
    fr = FakeRouter([{"expert": "devops", "token": "practiko"}])
    assert await route(fr, "Riavvia il container di practiko") == [("devops", "Riavvia il container di practiko")]


async def test_errore_400_poi_risposta_buona():
    fr = FakeRouter(RuntimeError("tool call validation failed: expected array, but got string"),
                    [{"expert": "devops", "task": "stato server"}])
    assert await route(fr, "com'è il server?") == [("devops", "stato server")]
    assert fr.calls == 2


async def test_lista_vuota_secondo_parere():
    fr = FakeRouter([], [{"expert": "finanze", "task": "pagamenti"}])
    assert await route(fr, "Cosa devo pagare questa settimana?") == [("finanze", "pagamenti")]
    assert fr.calls == 2


async def test_solo_nomi_sconosciuti_secondo_parere(caplog):
    fr = FakeRouter([{"expert": "meteo", "task": "x"}], [{"expert": "nutritionist", "task": "dieta"}])
    with caplog.at_level(logging.WARNING):
        assert await route(fr) == [("nutritionist", "dieta")]
    assert "esperto sconosciuto 'meteo'" in caplog.text


async def test_domanda_generale_resta_ad_alfred():
    fr = FakeRouter([], [])
    assert await route(fr, "Chi ha scritto i Promessi sposi?") == []
    assert fr.calls == 2


async def test_secondo_parere_che_fallisce_non_rompe_il_turno():
    fr = FakeRouter([], RuntimeError("400"))
    assert await route(fr, "Chi ha scritto i Promessi sposi?") == []


async def test_saluti_non_chiamano_il_modello():
    fr = FakeRouter()
    assert await route(fr, "Grazie mille, perfetto") == []
    assert fr.calls == 0


async def test_doppioni_e_massimo_tre():
    fr = FakeRouter([{"expert": e, "task": "t"} for e in
                     ["agenda", "Agenda", "istruzione", "Tutor", "spesa", "casa", "viaggi"]])
    assert [e for e, _ in await route(fr, "studio Flutter tre volte a settimana")] == ["agenda", "istruzione", "spesa"]


async def test_due_errori_di_fila_arrivano_al_servizio():
    """Comportamento voluto e invariato: dopo due 400 l'eccezione sale e il servizio risponde con l'errore."""
    fr = FakeRouter(RuntimeError("400"), RuntimeError("400"))
    with pytest.raises(RuntimeError):
        await route(fr)


@pytest.mark.parametrize("name", list(REG.experts))
def test_ogni_nome_e_ogni_etichetta_restano_se_stessi(name):
    label = REG.experts[name].label
    r = MODEL.model_validate({"assignments": [{"expert": name, "task": "t"}, {"expert": label, "task": "t"}]})
    assert [a.expert for a in r.assignments] == [name, name]


def test_nessun_nome_viene_confuso_con_un_altro():
    """La correzione dei refusi non deve mai trasformare un esperto in un altro."""
    import difflib
    keys = [n for n in REG.experts] + [s.label.lower() for s in REG.experts.values()]
    for k in keys:
        close = difflib.get_close_matches(k, [x for x in keys if x != k], n=1, cutoff=0.75)
        target = close and MODEL.model_validate({"assignments": [{"expert": close[0], "task": "t"}]}).assignments[0].expert
        mine = MODEL.model_validate({"assignments": [{"expert": k, "task": "t"}]}).assignments[0].expert
        assert not close or target == mine, (k, close)


# --- forme sbagliate di "assignments" viste nei log di Groq ---
@pytest.mark.parametrize("raw", [
    {"expert": "viaggi", "task": "ritardo del Frecciarossa 9541"},                       # oggetto invece di lista
    '[{"expert": "viaggi", "task": "ritardo del Frecciarossa 9541"}]\n</Cat',            # testo con residui
    '{"expert": "viaggi", "task": "ritardo del Frecciarossa 9541"}',                     # oggetto come testo
    {"assignments": [{"expert": "viaggi", "task": "ritardo del Frecciarossa 9541"}]},    # annidato
])
def test_forme_sbagliate_diventano_una_lista(raw):
    r = MODEL.model_validate({"assignments": raw})
    assert [(a.expert, a.task) for a in r.assignments] == [("viaggi", "ritardo del Frecciarossa 9541")]


def test_testo_illeggibile_diventa_lista_vuota():
    assert MODEL.model_validate({"assignments": "</Cat"}).assignments == []
    assert MODEL.model_validate({}).assignments == []


def test_lo_schema_per_groq_accetta_lista_oggetto_e_testo():
    """È Groq a validare: se lo schema dice solo "array", l'oggetto singolo viene rifiutato con un 400."""
    schema = MODEL.model_json_schema()["properties"]["assignments"]
    kinds = {x.get("type") or x.get("$ref", "").split("/")[-1] for x in schema["anyOf"]}
    assert kinds == {"array", "Assignment", "string"}


async def test_oggetto_singolo_nel_percorso_completo():
    fr = FakeRouter({"expert": "viaggi", "task": "ritardo"})
    assert await route(fr, "Il mio Frecciarossa 9541 è in ritardo?") == [("viaggi", "ritardo")]
    assert fr.calls == 1
