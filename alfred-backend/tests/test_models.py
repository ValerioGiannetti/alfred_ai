"""Profili automatici dei modelli e ripiego della vision."""
from __future__ import annotations

import pytest

from alfred_agents.config import Settings
from alfred_food.config import FoodConfig
from alfred_food.schemas import VisionItem, VisionResult
from alfred_food.vision import FallbackVision, OpenAIVision, VisionError, make_vision
from model_profiles import describe, profile_for

ENV = ["GROQ_MODEL", "GROQ_FAST_MODEL", "GROQ_REASONING_FORMAT", "GROQ_REASONING_EFFORT", "GROQ_FAST_REASONING_EFFORT",
       "GROQ_VISION_MODEL", "GROQ_VISION_REASONING_EFFORT", "VISION_PROVIDER", "VISION_FALLBACK", "GEMINI_API_KEY"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")


def test_qwen_default():
    s = Settings()
    assert (s.reasoning_format, s.reasoning_effort, s.fast_reasoning_effort) == ("parsed", None, "none")


def test_gpt_oss_cambiando_solo_il_nome(monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setenv("GROQ_FAST_MODEL", "openai/gpt-oss-20b")
    s = Settings()
    # gpt-oss non accetta reasoning_format e non conosce "none"
    assert (s.reasoning_format, s.reasoning_effort, s.fast_reasoning_effort) == (None, "medium", "low")
    from alfred_agents.brain import GroqBrain
    from alfred_agents.skills import SkillRegistry
    from alfred_agents.tools import build_tools
    from pathlib import Path
    reg = SkillRegistry(Path(__file__).resolve().parent.parent / "skills")
    b = GroqBrain(s, reg, build_tools(reg, None))
    assert b.worker.reasoning_format is None and b.worker.reasoning_effort == "medium"
    assert b.fast.reasoning_effort == "low"
    assert "PREVIEW" not in describe("esperti", s.model)
    assert "PREVIEW" in describe("foto", "qwen/qwen3.8-27b")


def test_override_e_modello_sconosciuto(monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "nuovo/modello-x")
    monkeypatch.setenv("GROQ_REASONING_EFFORT", "high")
    s = Settings()
    assert s.reasoning_format is None and s.reasoning_effort == "high" and s.fast_reasoning_effort is None
    assert not profile_for("nuovo/modello-x").known
    monkeypatch.setenv("GROQ_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setenv("GROQ_REASONING_FORMAT", "")  # vuoto = non inviare
    assert Settings().reasoning_format is None


def test_vision_profili(monkeypatch):
    v = make_vision(FoodConfig())
    assert isinstance(v, OpenAIVision) and v.label == "Groq" and v.extra_body == {"reasoning_effort": "none"}
    monkeypatch.setenv("GROQ_VISION_MODEL", "openai/gpt-oss-120b")
    with pytest.raises(ValueError, match="non legge immagini"):
        make_vision(FoodConfig())
    # con il ripiego configurato si usa direttamente Gemini
    monkeypatch.setenv("VISION_FALLBACK", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "g-test")
    v = make_vision(FoodConfig())
    assert v.label == "Gemini" and v.model == "gemini-3.1-flash-lite"
    assert str(v.client.base_url).startswith("https://generativelanguage.googleapis.com/v1beta/openai")


def test_vision_con_ripiego_attivo(monkeypatch):
    monkeypatch.setenv("VISION_FALLBACK", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "g-test")
    v = make_vision(FoodConfig())
    assert isinstance(v, FallbackVision) and v.primary.label == "Groq" and v.fallback.label == "Gemini"
    monkeypatch.delenv("GEMINI_API_KEY")
    assert isinstance(make_vision(FoodConfig()), OpenAIVision)  # senza chiave: solo il principale


class Fake:
    def __init__(self, result=None, error=False):
        self.result, self.error, self.calls = result, error, 0

    async def analyze(self, *a):
        self.calls += 1
        if self.error:
            raise VisionError("giù")
        return self.result


def _res(conf):
    return VisionResult(True, "pasta", [VisionItem("pasta", "pasta", 200, conf, 300, 10, 60, 2)])


async def test_fallback_su_errore_e_bassa_confidenza():
    good = _res(0.9)
    fb = Fake(_res(0.8))
    assert await FallbackVision(Fake(error=True), fb).analyze("", "", [], None, None) is fb.result
    p = Fake(good)
    fb = Fake(_res(0.8))
    assert await FallbackVision(p, fb).analyze("", "", [], None, None) is good and fb.calls == 0
    low = _res(0.2)
    fb = Fake(_res(0.8))
    assert await FallbackVision(Fake(low), fb).analyze("", "", [], None, None) is fb.result
    assert await FallbackVision(Fake(low), Fake(error=True)).analyze("", "", [], None, None) is low
