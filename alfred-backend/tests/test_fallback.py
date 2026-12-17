"""Modello di riserva quando Groq non risponde (fallback.py, docs/MODELLO_DI_RISERVA.md)."""
import asyncio
import types
from pathlib import Path

from alfred_agents import fallback as fb

ROOT = Path(__file__).resolve().parents[1]


class RateLimitError(Exception):
    pass


class BadRequest(Exception):
    status_code = 400


class Http503(Exception):
    def __init__(self):
        super().__init__("503")
        self.response = types.SimpleNamespace(status_code=503)


def test_is_transient():
    assert fb.is_transient(RateLimitError("429"))
    assert fb.is_transient(Http503())
    assert not fb.is_transient(BadRequest("tool_use_failed"))
    assert not fb.is_transient(ValueError("x"))


def test_breaker_opens_after_three_failures_then_closes():
    now = [0.0]
    b = fb.Breaker(clock=lambda: now[0])
    b.fail(), b.fail()
    assert not b.is_open()
    now[0] = 130          # il primo errore è fuori dalla finestra di 2 minuti
    b.fail()
    assert not b.is_open()
    b.fail(), b.fail()
    assert b.is_open()
    now[0] += 301
    assert not b.is_open()


class _Model:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, 0

    async def ainvoke(self, msgs, *a, **k):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def test_guarded_uses_fallback_only_for_service_errors():
    b = fb.Breaker()
    reserve = _Model("riserva")
    g = fb.guarded(_Model(error=RateLimitError()), reserve, b)
    assert asyncio.run(g.ainvoke(["ciao"])) == "riserva"
    bad = fb.guarded(_Model(error=BadRequest()), reserve, b)
    try:
        asyncio.run(bad.ainvoke(["ciao"]))
        raise AssertionError("doveva passare l'errore")
    except BadRequest:
        pass
    assert fb.guarded(_Model("groq"), None) is not None
    assert asyncio.run(fb.guarded(_Model("groq"), reserve, b).ainvoke([])) == "groq"


def test_guarded_goes_straight_to_reserve_when_breaker_open():
    now = [0.0]
    b = fb.Breaker(clock=lambda: now[0])
    groq = _Model(error=RateLimitError())
    reserve = _Model("riserva")
    g = fb.Guarded(groq, reserve, b)
    for _ in range(3):
        asyncio.run(g.ainvoke([]))
    assert b.is_open() and groq.calls == 3
    asyncio.run(g.ainvoke([]))
    assert groq.calls == 3 and reserve.calls == 4      # Groq saltato: niente secondi persi nei tentativi


def test_middleware_switches_model_on_service_error():
    b = fb.Breaker()
    seen = []

    class Req:
        def __init__(self, model):
            self.model = model

        def override(self, model):
            return Req(model)

    async def handler(req):
        seen.append(req.model)
        if req.model == "groq":
            raise RateLimitError()
        return "ok:" + req.model

    mw = fb.FallbackMiddleware("riserva", b)
    assert asyncio.run(mw.awrap_model_call(Req("groq"), handler)) == "ok:riserva"
    assert seen == ["groq", "riserva"]


def test_no_reserve_without_configuration(monkeypatch):
    for k in ("FALLBACK_LLM_URL", "FALLBACK_LLM_KEY", "FALLBACK_LLM_MODEL"):
        monkeypatch.delenv(k, raising=False)
    assert fb.make_llm(fb.FallbackConfig()) is None
    assert fb.status()["configured"] is False


def test_brain_attaches_reserve_when_configured(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_finta")
    monkeypatch.setenv("FALLBACK_LLM_URL", "https://api.cerebras.ai/v1")
    monkeypatch.setenv("FALLBACK_LLM_KEY", "csk_finta")
    monkeypatch.setenv("FALLBACK_LLM_MODEL", "qwen-3.8-27b")
    from alfred_agents.brain import GroqBrain
    from alfred_agents.config import Settings
    from alfred_agents.skills import SkillRegistry
    from alfred_agents.tools import build_tools
    reg = SkillRegistry(ROOT / "skills")
    brain = GroqBrain(Settings(), reg, build_tools(reg, None))
    assert brain._fb_worker is not None and brain._fb_worker.model_name == "qwen-3.8-27b"
    assert len(brain._mw) == 1 and isinstance(brain.worker_call, fb.Guarded)
    assert isinstance(brain.router.primary, fb.Guarded)


def test_real_agent_answers_with_reserve_when_groq_fails():
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage, HumanMessage

    class Down(GenericFakeChatModel):
        async def _agenerate(self, *a, **k):
            raise RateLimitError("429 Too Many Requests")

        def bind_tools(self, tools, **kw):
            return self

    class Reserve(GenericFakeChatModel):
        def bind_tools(self, tools, **kw):
            return self

    groq = Down(messages=iter([]))
    reserve = Reserve(messages=iter([AIMessage(content="Risposta dalla riserva")]))
    agent = create_agent(groq, tools=[], system_prompt="Sei Alfred", middleware=[fb.FallbackMiddleware(reserve, fb.Breaker())])
    out = asyncio.run(agent.ainvoke({"messages": [HumanMessage(content="ciao")]}))
    assert out["messages"][-1].content == "Risposta dalla riserva"
