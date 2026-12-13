"""Test di unità: calcolo macro, piani, skill, memoria Qdrant (in-memory) e il vero GroqBrain con un modello finto."""
from __future__ import annotations

import asyncio
import hashlib
import math
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from qdrant_client import AsyncQdrantClient, models

from alfred_agents.brain import GroqBrain
from alfred_agents.config import Settings
from alfred_agents.memory import Memory
from alfred_agents.plans import (DayOut, ExpertOut, PlanItemOut, PlanOut, apply_update, check_plan, norm_time,
                                 to_app_plan)
from alfred_agents.skills import SkillRegistry, parse_frontmatter
from alfred_agents.tools import Turn, build_tools, compute_macros, current_turn

ROOT = Path(__file__).resolve().parent.parent
DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


# --------------------------------------------------------------------------- macro
def test_mifflin_st_jeor():
    r = compute_macros(78, 180, 35, "M", "moderato", "dimagrimento")
    bmr = 10 * 78 + 6.25 * 180 - 5 * 35 + 5  # 1730
    assert r["bmr"] == round(bmr) and r["tdee"] == round(bmr * 1.55)
    assert abs(r["target_kcal"] - bmr * 1.55 * 0.8) < 15
    assert r["protein_g"] == 156 and r["fat_g"] >= 62
    assert r["method"] == "Mifflin-St Jeor" and not r["notes"]


def test_macro_soglia_minima_e_dati_mancanti():
    r = compute_macros(48, 155, 30, "F", "sedentario", "dimagrimento")
    assert r["target_kcal"] >= 1200 * 0.98
    r = compute_macros(80, None, None, None, None, None)
    assert r["method"] == "stima approssimata" and len(r["notes"]) == 2


# --------------------------------------------------------------------------- piani
def _plan(days=DAYS, kcal=(500, 700, 800)) -> PlanOut:
    return PlanOut(title="P", target_kcal=2000, days=[DayOut(day=d, items=[
        PlanItemOut(time=t, title=n, kcal=k) for t, n, k in zip(("08:00", "13:00", "20:00"), ("C", "P", "Ce"), kcal)])
        for d in days])


def test_check_plan():
    assert check_plan(_plan(), "nutrition") == []
    problems = check_plan(_plan(days=DAYS[:5], kcal=(300, 300, 300)), "nutrition")
    assert any("Sabato" in p for p in problems) and any("lontano dal target" in p for p in problems)


def test_update_e_conversione():
    base = _plan()
    out = ExpertOut(message="ok", plan_action="update", new_title="Nuovo",
                    replace_days=[DayOut(day="TUE", items=[PlanItemOut(time="21.15", title="Cena", kcal=650)])],
                    notes_to_add=["Più verdure"])
    new = apply_update(base, out)
    assert new.title == "Nuovo" and [d.day for d in new.days] == DAYS and new.notes == "Più verdure"
    app = to_app_plan(new, "nutrition", "id1", "active")
    tue = app["days"][1]
    assert tue["items"] == [{"time": "21:15", "title": "Cena", "tag": "650 kcal", "notify": True, "kcal": 650}]
    assert app["status"] == "active" and "Obiettivo: 2000 kcal" in app["notes"]
    assert norm_time("7:5") is None and norm_time("25:00") is None and norm_time("9:05") == "09:05"


# --------------------------------------------------------------------------- skill
def test_skill_registry():
    reg = SkillRegistry(ROOT / "skills")
    assert set(reg.experts) == {"nutritionist", "personal_trainer", "concierge", "agenda", "comunicazioni", "briefing", "spesa", "casa", "finanze", "viaggi", "cuoco", "istruzione", "pratiche", "devops", "officina", "meccanica", "elettrica", "informatica", "biochimica"}
    assert reg.skills["nutritionist"].domain == "nutrition"
    assert "Linee guida nutrizionali" in reg.skills["nutritionist"].prompt  # references piccole incluse
    assert "[cite" not in reg.skills["nutritionist"].prompt
    for s in reg.skills.values():
        assert s.description and s.label
    meta, body = parse_frontmatter("---\nname: x\ndescription: riga uno\n  riga due\n---\ncorpo")
    assert meta["description"] == "riga uno riga due" and body == "corpo"


# --------------------------------------------------------------------------- memoria
class HashEmbedder:
    """Embedding finto ma stabile: bag-of-words su 64 dimensioni."""
    dim = 64

    def _vec(self, text: str) -> list[float]:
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


async def test_memoria_qdrant_ibrida():
    import warnings
    warnings.filterwarnings("ignore", message="Payload indexes")
    mem = Memory(AsyncQdrantClient(":memory:"), "t", HashEmbedder())
    await mem.setup()
    a = await mem.remember("u1", "Preferisce allenarsi la sera dopo il lavoro", "training", "preference")
    b = await mem.remember("u1", "Preferisce allenarsi la sera dopo il lavoro", "training", "preference")
    assert a == b  # dedupe
    await mem.remember("u1", "Ama la trattoria Da Enzo a Trastevere", "concierge", "preference")
    await mem.remember("u2", "Preferisce allenarsi la mattina", "training", "preference")
    hits = await mem.recall("u1", "quando preferisce allenarsi", "training")
    assert [h["user_id"] for h in hits] == ["u1"]  # filtro utente + dominio (general|training)
    assert "sera" in hits[0]["text"]
    assert len(await mem.recall("u1", "trattoria", None)) == 2
    await mem.forget("u1")
    assert await mem.recall("u1", "allenarsi", None) == []
    assert len(await mem.recall("u2", "allenarsi", None)) == 1


# --------------------------------------------------------------------------- GroqBrain reale con modello finto
class ScriptedModel(BaseChatModel):
    script: list[AIMessage]
    seen: list[list[Any]] = []
    kwargs_seen: list[dict] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(list(messages))
        self.kwargs_seen.append(kwargs)
        return ChatResult(generations=[ChatGeneration(message=self.script.pop(0))])


def _full_week():
    return PlanOut(title="Piano", target_kcal=2000, days=[DayOut(day=d, items=[
        PlanItemOut(time="08:00", title="Colazione", kcal=500), PlanItemOut(time="13:00", title="Pranzo", kcal=800),
        PlanItemOut(time="20:00", title="Cena", kcal=700)]) for d in DAYS])


async def test_groqbrain_esperto_poi_formatter_strict(monkeypatch):
    """Esperto con tool → testo; formatter json_schema strict → ExpertOut; correzione se il piano è incompleto."""
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_finta")
    from langchain.agents import create_agent

    reg = SkillRegistry(ROOT / "skills")
    tools = build_tools(reg, None)
    brain = GroqBrain(Settings(), reg, tools)  # verifica che i parametri di ChatGroq siano validi
    assert brain.worker.reasoning_format == "parsed" and brain.fast.reasoning_effort == "none"
    assert brain.formatter.strict is True and brain.formatter.llm.max_tokens >= 14000
    assert set(brain.agents) == {"nutritionist", "personal_trainer", "concierge", "agenda", "comunicazioni", "briefing", "spesa", "casa", "finanze", "viaggi", "cuoco", "istruzione", "pratiche", "devops", "officina", "meccanica", "elettrica", "informatica", "biochimica"}

    agent_model = ScriptedModel(script=[
        AIMessage(content="", tool_calls=[{"name": "calculate_daily_macros", "args": {"goal": "dimagrimento"},
                                            "id": "t1"}]),
        AIMessage(content="Ecco il piano: colazione 500 kcal, pranzo 800, cena 700, tutti i giorni."),
    ], seen=[], kwargs_seen=[])
    brain.agents["nutritionist"] = create_agent(agent_model, tools=tools["nutritionist"],
                                                system_prompt=reg.skills["nutritionist"].prompt)
    incomplete = _full_week().model_copy(update={"days": _full_week().days[:6]})
    brain.formatter.llm = ScriptedModel(script=[
        AIMessage(content=ExpertOut(message="Ecco il piano", plan_action="create", plan=incomplete).model_dump_json()),
        AIMessage(content="```json\n" + ExpertOut(message="Ecco il piano corretto", plan_action="create",
                                                  plan=_full_week()).model_dump_json() + "\n```"),
    ], seen=[], kwargs_seen=[])
    token = current_turn.set(Turn(user_id="u", profile={"weight_kg": 78, "height_cm": 180, "age": 35, "sex": "M"}))
    try:
        res = await brain.run_expert("nutritionist", "crea il piano", [HumanMessage(content="Fammi la dieta")], "ctx")
    finally:
        current_turn.reset(token)
    assert res.plan_action == "create" and res.message == "Ecco il piano corretto"
    assert len(res.out["plan"]["days"]) == 7
    tool_msgs = [m for m in agent_model.seen[1] if isinstance(m, ToolMessage)]
    assert "Mifflin-St Jeor" in tool_msgs[0].content           # il tool ha letto il profilo dal turno
    system = agent_model.seen[0][0].content
    assert system.startswith("## Il carattere di Alfred")              # carattere comune in testa…
    assert "\n\nSei la **Nutrizionista**" in system                      # …poi la skill dell'esperto
    assert "[Contesto, non visibile all'utente]" in agent_model.seen[0][-1].content
    fmt = brain.formatter.llm.kwargs_seen[0]["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    assert '"default"' not in __import__("json").dumps(fmt["json_schema"]["schema"])
    assert "Domenica" in brain.formatter.llm.seen[1][-1].content  # la correzione chiede il giorno mancante
    assert any("Ecco il piano: colazione" in str(m.content) for m in brain.formatter.llm.seen[0])


async def test_formatter_fallito_restituisce_il_testo(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_finta")
    from langchain.agents import create_agent
    reg = SkillRegistry(ROOT / "skills")
    tools = build_tools(reg, None)
    brain = GroqBrain(Settings(), reg, tools)
    brain.agents["personal_trainer"] = create_agent(ScriptedModel(script=[
        AIMessage(content="In quali giorni ti alleni e a che ora?")], seen=[], kwargs_seen=[]), tools=[])
    brain.formatter.llm = ScriptedModel(script=[AIMessage(content="non è json")], seen=[], kwargs_seen=[])
    res = await brain.run_expert("personal_trainer", "scheda", [HumanMessage(content="scheda")], "ctx")
    assert res.message == "In quali giorni ti alleni e a che ora?" and res.out is None


def test_data_di_inizio():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from alfred_agents.plans import effective_start
    z = ZoneInfo("Europe/Rome")
    plan = _plan()                                    # ogni giorno: 08:00, 13:00, 20:00
    mon_6 = datetime(2026, 11, 30, 6, 0, tzinfo=z)    # lunedì alle 6
    mon_15 = datetime(2026, 11, 30, 15, 0, tzinfo=z)
    assert str(effective_start(plan, mon_15)) == "2026-12-01"                       # default: domani
    plan.start_date = "2026-11-30"
    assert str(effective_start(plan, mon_6)) == "2026-11-30"                         # oggi, in tempo
    assert str(effective_start(plan, mon_15)) == "2026-12-01"                        # oggi ma già passato
    plan.start_date = "2026-12-07"
    assert str(effective_start(plan, mon_15)) == "2026-12-07"                        # data scelta
    plan.start_date = "2026-11-25"                                                   # conferma giorni dopo
    assert str(effective_start(plan, mon_15)) == "2026-12-01"
    rest = PlanOut(title="R", start_date="2026-11-30", days=[DayOut(day="MON", items=[])])
    assert str(effective_start(rest, mon_15)) == "2026-11-30"                        # oggi riposo: va bene
    assert to_app_plan(plan, "nutrition", "x")["startDate"] == "2026-11-25"


async def test_ricetta_strutturata(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_finta")
    from alfred_agents.plans import RecipeOut
    reg = SkillRegistry(ROOT / "skills")
    brain = GroqBrain(Settings(), reg, build_tools(reg, None))
    out = RecipeOut(title="Porridge", servings=1, minutes=10, ingredients=[], steps=["Cuoci"], tips=[])
    brain.formatter.llm = ScriptedModel(script=[AIMessage(content=out.model_dump_json())], seen=[], kwargs_seen=[])
    r = await brain.recipe("Porridge", "Avena 60 g", 400, "- Allergie: lattosio")
    assert r.steps == ["Cuoci"]
    sent = brain.formatter.llm.seen[0][-1].content
    assert "ESATTAMENTE" in sent and "lattosio" in sent and "Avena 60 g" in sent
    assert brain.formatter.llm.kwargs_seen[0]["response_format"]["json_schema"]["name"] == "RecipeOut"



# --------------------------------------------------------------------------- modifiche ed eliminazione dei programmi
def test_modifiche_puntuali_lasciano_intatto_il_resto():
    from alfred_agents.plans import DayOut, ExpertOut, ItemOp, PlanItemOut, PlanOut, apply_update
    base = PlanOut(title="Forza", days=[
        DayOut(day="MON", title="Upper", items=[
            PlanItemOut(time="18:00", title="Panca piana", sets=4, reps=8, rest_sec=120),
            PlanItemOut(time="18:00", title="Lat machine", sets=3, reps=10, rest_sec=90),
            PlanItemOut(time="18:00", title="Plank", sets=3, hold_sec=40, rest_sec=60, exercise="plank")]),
        DayOut(day="WED", title="Lower", items=[PlanItemOut(time="18:00", title="Squat", sets=4, reps=8, exercise="squat")])])
    out = ExpertOut(message="ok", plan_action="update", item_ops=[
        ItemOp(day="MON", op="add", position=3, item=PlanItemOut(title="Curl con manubri", sets=3, reps=12, rest_sec=60)),
        ItemOp(day="MON", op="replace", target="lat machine", item=PlanItemOut(title="Trazioni", sets=3, reps=6)),
        ItemOp(day="WED", op="remove", target="squat"),
        ItemOp(day="FRI", op="remove", target="niente")])            # voce inesistente: ignorata
    new = apply_update(base, out)
    mon = new.days[0].items
    assert [i.title for i in mon] == ["Panca piana", "Trazioni", "Curl con manubri", "Plank"]
    assert mon[0].rest_sec == 120 and mon[3].hold_sec == 40          # il resto è rimasto com'era
    assert mon[1].time == "18:00" and mon[2].time == "18:00"         # orario della sessione ereditato
    assert new.days[1].items == []
    assert [i.title for i in base.days[0].items][1] == "Lat machine"  # l'originale non cambia


def test_eliminazione_solo_se_chiesta(monkeypatch):
    import asyncio
    from alfred_agents import assistant_tools as at
    from alfred_agents.actions import ActionManager
    from alfred_agents.tools import Turn, _delete_tool, current_turn, set_plan_deleter, wants_plan_deleted
    assert wants_plan_deleted("Elimina il piano di allenamento")
    assert wants_plan_deleted("non voglio più la dieta")
    for t in ("Aggiungi un esercizio per i bicipiti", "togli lo squat dal piano",
              "elimina l'esercizio del lunedì dal programma", "cancella il pasto di martedì"):
        assert not wants_plan_deleted(t), t
    at.configure(actions=ActionManager())

    async def deleter(u, d):
        return True
    set_plan_deleter(deleter)

    async def run(text):
        t = Turn(user_id="u", profile={}, user_text=text)
        tok = current_turn.set(t)
        try:
            return await _delete_tool("training", "di allenamento").ainvoke({}), t.proposals
        finally:
            current_turn.reset(tok)
    out, props = asyncio.run(run("aggiungi un esercizio per le spalle"))
    assert "NON eliminato" in out and props == []
    out, props = asyncio.run(run("elimina la scheda"))
    assert props and props[0]["payload"]["kind"] == "plan.delete"


def test_carattere_comune_a_tutta_la_squadra():
    reg = SkillRegistry(ROOT / "skills")
    first = {s.prompt.split("\n\n")[0] for s in reg.skills.values()}
    assert len(first) == 1 and next(iter(first)).startswith("## Il carattere di Alfred")
    assert "Il carattere di Alfred" not in reg.orchestrator.body          # il router usa solo il corpo


async def test_alfred_risponde_con_la_fonte(monkeypatch):
    """Domanda di cultura generale: Alfred chiama wiki_lookup e risponde citando il link."""
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_finta")
    from langchain.agents import create_agent
    from alfred_agents import knowledge as kn
    reg = SkillRegistry(ROOT / "skills")
    brain = GroqBrain(Settings(), reg, build_tools(reg, None))
    assert brain.chat_agent is not None

    async def fake_wiki(query):
        return kn.format_wiki({"title": "Canberra", "extract": "Capitale dell'Australia.",
                               "content_urls": {"desktop": {"page": "https://it.wikipedia.org/wiki/Canberra"}}})
    from langchain_core.tools import StructuredTool
    wiki = StructuredTool.from_function(coroutine=fake_wiki, name="wiki_lookup", description="wiki",
                                        args_schema=kn.WikiInput)
    model = ScriptedModel(script=[
        AIMessage(content="", tool_calls=[{"name": "wiki_lookup", "args": {"query": "capitale Australia"},
                                           "id": "c1"}]),
        AIMessage(content="Canberra. Fonte: https://it.wikipedia.org/wiki/Canberra")], seen=[], kwargs_seen=[])
    brain.chat_agent = create_agent(model, tools=[wiki], system_prompt=reg.orchestrator.prompt)
    reply = await brain.chat([HumanMessage(content="qual è la capitale dell'Australia?")], "ctx")
    assert reply.endswith("https://it.wikipedia.org/wiki/Canberra")
    assert any("Capitale dell'Australia." in str(m.content) for m in model.seen[1])   # il modello ha letto l'estratto


def test_progetti_vanno_all_officina():
    """Un progetto che parla di battito o fitness non deve finire al Personal Trainer."""
    from alfred_agents.brain import Assignment, Route, project_guard
    ex = {"officina", "personal_trainer", "nutritionist", "devops"}

    def r(*names):
        return Route(assignments=[Assignment(expert=n, task="x") for n in names])
    out = project_guard("Riprendi il progetto del bracciale per il battito", r("personal_trainer"), ex)
    assert [a.expert for a in out.assignments] == ["officina"]
    out = project_guard("Apri il progetto Bionny", r(), ex)
    assert [a.expert for a in out.assignments] == ["officina"]
    both = project_guard("Nel progetto del bracciale aggiungi la scheda di allenamento", r("personal_trainer"), ex)
    assert [a.expert for a in both.assignments] == ["personal_trainer", "officina"]
    keep = project_guard("Mostrami il mio corpo in 3D", r("personal_trainer"), ex)
    assert [a.expert for a in keep.assignments] == ["personal_trainer"]
    assert project_guard("Fammi una scheda per la palestra", r("personal_trainer"), ex).assignments[0].expert \
        == "personal_trainer"
    assert [a.expert for a in project_guard("deploy del progetto", r("devops"), ex).assignments] == ["devops"]


def test_cad_e_ologrammi_vanno_all_officina():
    from alfred_agents.brain import Assignment, Route, project_guard
    experts = {"officina", "meccanica", "elettrica", "personal_trainer", "nutritionist"}

    def route(text, chosen):
        r = Route(assignments=[Assignment(expert=c, task=text) for c in chosen])
        return [a.expert for a in project_guard(text, r, experts).assignments]
    occhiali = "Fammi il CAD e l'ologramma degli occhiali da sole con display, lenti a goccia stile Ray-Ban"
    assert route(occhiali, []) == ["officina"]
    assert route(occhiali, ["meccanica"]) == ["meccanica", "officina"]      # l'ingegnere resta per i calcoli
    assert route("fammi vedere l'ologramma del bracciale", []) == ["officina"]
    assert route("che freccia ha una trave IPE 200 lunga 4 m?", ["meccanica"]) == ["meccanica"]
    assert route("fammi la scansione 3d del mio corpo", ["personal_trainer"]) == ["personal_trainer"]


def test_domande_sul_server_vanno_a_devops():
    """Senza DevOps Alfred risponde da solo e promette una risposta che non arriva: il controllo lo aggiunge."""
    from alfred_agents.brain import Assignment, Route, server_guard
    experts = {"devops", "officina", "informatica", "agenda", "comunicazioni", "personal_trainer"}

    def route(text, chosen):
        r = Route(assignments=[Assignment(expert=c, task=text) for c in chosen])
        return [a.expert for a in server_guard(text, r, experts).assignments]
    for q in ("Quali container si sono fermati?", "il backend è giù?", "guarda i log di caddy",
              "com'è il server?", "quanto spazio su disco resta?", "ci sono pull request da revisionare?",
              "il deploy è andato?", "quando scade il certificato https?"):
        assert route(q, []) == ["devops"], q
    # già scelto: niente doppioni
    assert route("Quali container si sono fermati?", ["devops"]) == ["devops"]
    # incidente con un altro esperto scelto: DevOps si aggiunge
    assert route("il container di alfred si è fermato, avvisa via email", ["comunicazioni"]) == \
        ["comunicazioni", "devops"]
    # al massimo tre esperti
    assert len(route("docker fermato?", ["agenda", "comunicazioni", "officina"])) == 3
    # non è lo stato del server
    assert route("fammi un rapporto sui bonus casa e salvalo sul server", []) == []
    assert route("scrivimi un docker compose per il progetto", ["officina"]) == ["officina"]
    assert route("che tempo fa domani?", []) == []
    assert route("Quali container si sono fermati?", []) == ["devops"]
    # senza DevOps registrato non cambia nulla
    assert server_guard("container fermati?", Route(assignments=[]), {"officina"}).assignments == []
    # un link o una ricerca su GitHub non sono lavoro di DevOps
    assert route("leggi https://example.com/articolo", []) == []
    assert route("cercami su github una libreria per i grafici", []) == []
    assert route("mi serve il certificato medico per la palestra", []) == []
