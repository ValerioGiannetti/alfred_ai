"""Chiamate ai tool malformate su Groq ("tool_use_failed"): altri tentativi a temperatura bassa, poi riserva."""
import asyncio
from types import SimpleNamespace

import pytest

from alfred_agents.brain import GroqBrain as Brain

ERR = Exception("Error code: 400 - {'error': {'code': 'tool_use_failed', 'failed_generation': '<tool_call>…'}}")


class Agent:
    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), []

    async def ainvoke(self, payload):
        self.calls.append(payload)
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return o


def make(fallback=""):
    b = Brain.__new__(Brain)
    b.settings = SimpleNamespace(model="qwen", tool_fallback_model=fallback)
    b.steady_used = []
    steady = {}

    def steady_agent(name, model):
        b.steady_used.append(model)
        return steady[model]
    b._steady_agent = steady_agent
    return b, steady


def test_retry_steady_then_ok():
    b, steady = make()
    steady["qwen"] = Agent([ERR, {"messages": ["ok"]}])
    out = asyncio.run(b._invoke_agent(Agent([ERR]), ["msg"], "officina"))
    assert out == {"messages": ["ok"]} and b.steady_used == ["qwen", "qwen"]


def test_fallback_model_last():
    b, steady = make("openai/gpt-oss-120b")
    steady["qwen"] = Agent([ERR])
    steady["openai/gpt-oss-120b"] = Agent([{"messages": ["ok"]}])
    out = asyncio.run(b._invoke_agent(Agent([ERR]), ["msg"], "officina"))
    assert out == {"messages": ["ok"]} and b.steady_used == ["qwen", "openai/gpt-oss-120b"]


def test_other_errors_not_retried():
    b, _ = make()
    with pytest.raises(ValueError):
        asyncio.run(b._invoke_agent(Agent([ValueError("x")]), ["msg"], "officina"))
    assert b.steady_used == []


def test_gives_up_with_last_error():
    b, steady = make()
    steady["qwen"] = Agent([ERR, ERR])
    with pytest.raises(Exception, match="tool_use_failed"):
        asyncio.run(b._invoke_agent(Agent([ERR]), ["msg"], "officina"))


def test_structured_output_falls_back_to_json_schema():
    from alfred_agents.brain import Learned, _Robust

    class Fmt:
        async def parse(self, model, msgs):
            return model(memories=[])

    r = _Robust(Agent([ERR]), Fmt(), Learned)
    assert asyncio.run(r.ainvoke(["prompt"])) == Learned(memories=[])
    r = _Robust(Agent([ValueError("x")]), Fmt(), Learned)
    with pytest.raises(ValueError):
        asyncio.run(r.ainvoke(["prompt"]))


def test_risposta_onesta_sulle_azioni_da_confermare():
    """'Eliminato!' mentre la card aspetta la conferma: la risposta deve dirlo."""
    from alfred_agents.service import honest_reply
    from alfred_agents.tools import Turn
    t = Turn(user_id="u")
    assert honest_reply("Fatto, progetto eliminato.", t) == "Fatto, progetto eliminato."
    t.pending_actions.append("Elimina il progetto «Bionny»")
    out = honest_reply("Il progetto è stato eliminato.", t)
    assert "Non è ancora fatto" in out and "Bionny" in out
    ok = "Ti ho mostrato la card: conferma e lo elimino."
    assert honest_reply(ok, t) == ok
    t2 = Turn(user_id="u")
    t2.refused_actions.append("eliminazione")
    assert "non ho cancellato nulla" in honest_reply("Ho eliminato il progetto.", t2)
    assert honest_reply("Ecco i tuoi progetti.", t2) == "Ecco i tuoi progetti."
