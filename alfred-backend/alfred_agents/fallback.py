"""Modello di riserva: se Groq non risponde, Alfred non resta muto.

Il fornitore di riserva è qualunque servizio compatibile con le API di OpenAI. Quello scelto è Cerebras:
- non conserva prompt e risposte (zero data retention di default) e non li usa per addestrare;
- è il più veloce sul mercato;
- serve lo stesso modello che usiamo su Groq (Qwen 3.8 27B), quindi prompt e tool si comportano allo stesso modo.

Configurazione nel `.env` del server (vuota = nessuna riserva, tutto come prima):
    FALLBACK_LLM_URL=https://api.cerebras.ai/v1
    FALLBACK_LLM_KEY=...
    FALLBACK_LLM_MODEL=qwen-3.8-27b          # esperti e Alfred
    FALLBACK_FAST_MODEL=qwen-3.8-27b         # smistamento ed estrattori (vuoto = FALLBACK_LLM_MODEL)

Come funziona:
- si passa alla riserva solo per gli errori di **servizio** di Groq: limite di richieste (429), errori del server
  (5xx), timeout, connessione caduta. Gli errori della richiesta (400, chiamate ai tool malformate) restano a Groq
  e ai ripieghi che c'erano già;
- `Breaker`: dopo 3 errori di servizio in 2 minuti, per 5 minuti si va **diretti** sulla riserva, senza perdere
  secondi nei tentativi su Groq. Poi si riprova Groq;
- agenti (esperti, Alfred): `FallbackMiddleware`, un middleware di `create_agent`;
- chiamate dirette e output strutturato (smistamento, estrattori): `guarded()`;
- i consumi della riserva si contano a parte (fornitore «riserva», usage.py).
"""
from __future__ import annotations

import logging
import os
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

TRANSIENT_NAMES = {"RateLimitError", "APIConnectionError", "APITimeoutError", "InternalServerError",
                   "ServiceUnavailableError", "TimeoutException", "ConnectError", "ReadTimeout", "ConnectTimeout",
                   "RemoteProtocolError", "TimeoutError"}


def is_transient(e: BaseException) -> bool:
    """Errore di servizio (vale la pena cambiare fornitore), non errore della richiesta."""
    for x in (e, getattr(e, "__cause__", None)):
        if x is None:
            continue
        if type(x).__name__ in TRANSIENT_NAMES:
            return True
        status = getattr(x, "status_code", None) or getattr(getattr(x, "response", None), "status_code", None)
        if isinstance(status, int) and (status == 429 or status >= 500):
            return True
    return False


@dataclass
class Breaker:
    """Interruttore: troppi errori di servizio in poco tempo → riserva diretta per un po'."""
    threshold: int = 3
    window_s: float = 120
    cooldown_s: float = 300
    clock: Any = time.monotonic
    _fails: deque = field(default_factory=deque)
    _open_until: float = 0.0

    def is_open(self) -> bool:
        return self.clock() < self._open_until

    def fail(self) -> None:
        now = self.clock()
        self._fails.append(now)
        while self._fails and now - self._fails[0] > self.window_s:
            self._fails.popleft()
        if len(self._fails) >= self.threshold and not self.is_open():
            self._open_until = now + self.cooldown_s
            self._fails.clear()
            log.warning("Groq non risponde: per %d minuti uso il modello di riserva", int(self.cooldown_s // 60))

    def ok(self) -> None:
        self._fails.clear()


BREAKER = Breaker()


@dataclass
class FallbackConfig:
    url: str = field(default_factory=lambda: os.getenv("FALLBACK_LLM_URL", "").strip())
    key: str = field(default_factory=lambda: os.getenv("FALLBACK_LLM_KEY", "").strip())
    model: str = field(default_factory=lambda: os.getenv("FALLBACK_LLM_MODEL", "").strip())
    fast_model: str = field(default_factory=lambda: os.getenv("FALLBACK_FAST_MODEL", "").strip())
    timeout: float = field(default_factory=lambda: float(os.getenv("FALLBACK_LLM_TIMEOUT", "40")))

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.key and self.model)


def make_llm(cfg: FallbackConfig, fast: bool = False, temperature: float = 0.3, max_tokens: int = 4096,
             agent: str | None = None):
    """Client di riserva (OpenAI-compatibile), oppure None se la riserva non è configurata."""
    if not cfg.enabled:
        return None
    from langchain_openai import ChatOpenAI

    from .usage import meter
    return ChatOpenAI(base_url=cfg.url, api_key=cfg.key, model=(cfg.fast_model or cfg.model) if fast else cfg.model,
                      temperature=temperature, max_tokens=max_tokens, timeout=cfg.timeout, max_retries=1,
                      **meter(agent=agent, provider="riserva"))


def _middleware_base():
    from langchain.agents.middleware import AgentMiddleware
    return AgentMiddleware


class FallbackMiddleware(_middleware_base()):
    """Per `create_agent`: Groq finché risponde, la riserva quando non risponde (o quando l'interruttore è aperto)."""

    def __init__(self, fallback_model, breaker: Breaker | None = None):
        super().__init__()
        self.fallback_model = fallback_model
        self.breaker = breaker or BREAKER

    async def awrap_model_call(self, request, handler):
        from langgraph.errors import GraphBubbleUp
        if self.breaker.is_open():
            return await handler(request.override(model=self.fallback_model))
        try:
            res = await handler(request)
            self.breaker.ok()
            return res
        except GraphBubbleUp:
            raise
        except Exception as e:  # noqa: BLE001
            if not is_transient(e):
                raise
            self.breaker.fail()
            log.info("Groq: %s, rispondo con la riserva", type(e).__name__)
            return await handler(request.override(model=self.fallback_model))

    def wrap_model_call(self, request, handler):    # versione sincrona (non usata dal servizio, per completezza)
        if self.breaker.is_open():
            return handler(request.override(model=self.fallback_model))
        try:
            res = handler(request)
            self.breaker.ok()
            return res
        except Exception as e:  # noqa: BLE001
            if not is_transient(e):
                raise
            self.breaker.fail()
            return handler(request.override(model=self.fallback_model))


class Guarded:
    """Per le chiamate dirette (`ainvoke`) e l'output strutturato: stessa logica del middleware."""

    def __init__(self, primary, fallback, breaker: Breaker | None = None):
        self.primary, self.fallback, self.breaker = primary, fallback, breaker or BREAKER

    async def ainvoke(self, msgs, *args, **kwargs):
        if self.fallback is not None and self.breaker.is_open():
            return await self.fallback.ainvoke(msgs, *args, **kwargs)
        try:
            res = await self.primary.ainvoke(msgs, *args, **kwargs)
            self.breaker.ok()
            return res
        except Exception as e:  # noqa: BLE001
            if self.fallback is None or not is_transient(e):
                raise
            self.breaker.fail()
            log.info("Groq: %s, rispondo con la riserva", type(e).__name__)
            return await self.fallback.ainvoke(msgs, *args, **kwargs)

    def __getattr__(self, name):          # bind(), with_structured_output()… restano quelli del primario
        return getattr(self.primary, name)


def guarded(primary, fallback, breaker: Breaker | None = None):
    """`primary` così com'è se non c'è riserva; altrimenti avvolto in Guarded."""
    return primary if fallback is None else Guarded(primary, fallback, breaker)


def status() -> dict:
    """Per DevOps e i test: riserva in uso adesso?"""
    return {"configured": FallbackConfig().enabled, "active": BREAKER.is_open()}
