"""Tutte le chiamate ai modelli Groq passano da qui.

Il grafo e la sessione parlano con un `Brain`: nei test si sostituisce con uno finto, senza rete.
"""
from __future__ import annotations

import re

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, Sequence

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from .lenient import lenient_tools
from .plans import ExerciseOut, ExpertOut, PlanOut, RecipeOut, check_plan

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Schemi delle decisioni
# ---------------------------------------------------------------------------
class Assignment(BaseModel):
    expert: str = Field(description="Nome esatto dell'esperto dall'elenco")
    task: str = Field(description="Cosa deve fare l'esperto per questa richiesta, in una frase")


class Route(BaseModel):
    assignments: list[Assignment] = Field(
        default_factory=list,
        description="Esperti da coinvolgere (lavorano in parallelo). Lista vuota = risponde Alfred direttamente")


ALIASES = {"trainer": "personal_trainer", "personal trainer": "personal_trainer", "allenamento": "personal_trainer",
           "nutrizionista": "nutritionist", "dieta": "nutritionist", "tutor": "istruzione", "studio": "istruzione",
           "burocrazia": "pratiche", "calendario": "agenda", "email": "comunicazioni", "posta": "comunicazioni",
           "ricette": "cuoco", "viaggio": "viaggi", "server": "devops"}


# Messaggi a cui risponde Alfred senza chiamare il router (zero token, zero errori di instradamento):
# saluti e ringraziamenti brevi fatti SOLO di queste parole, e domande su cosa Alfred ricorda.
_SMALL_TALK_WORDS = set("""
ciao alfred salve buongiorno buonasera buonanotte buon pomeriggio giorno sera notte hey ehi ei hola
grazie mille tante infinite davvero ok okay okk va bene benissimo perfetto ottimo top super grande sei
gentile gentilissimo d'accordo daccordo capito chiaro tutto a dopo presto domani ci vediamo sentiamo e anche
te tu così sì si no niente nulla figurati prego bravo brava fantastico magnifico 👍 🙏 😊 ❤️
""".split())
_MEMORY_QUESTION = re.compile(
    r"\b(?:cosa|che cosa|che|quanto) (?:ricordi|sai|hai (?:memorizzato|imparato|capito)|conosci) (?:di|su) me\b"
    r"|\bchi sono io\b|\bcosa sai di me\b", re.I)


def _groq_error(e: Exception) -> str:
    """Errore di Groq leggibile: il motivo intero e cosa aveva scritto il modello (failed_generation)."""
    body = getattr(e, "body", None)
    err = body.get("error", body) if isinstance(body, dict) else None
    if isinstance(err, dict):
        msg = str(err.get("message", ""))
        gen = err.get("failed_generation")
        return f"{msg} · il modello aveva scritto: {str(gen)[:300]}" if gen else msg
    return str(e)[:400]


def needs_no_expert(text: str) -> bool:
    t = text.strip().lower()
    if not t or len(t) > 80:
        return False
    if _MEMORY_QUESTION.search(t):
        return True
    words = re.findall(r"[\w'’]+|[👍🙏😊❤️]", t)
    return 0 < len(words) <= 8 and all(w.replace("’", "'") in _SMALL_TALK_WORDS for w in words)


def route_model(names: list[str], labels: dict[str, str] | None = None) -> type[BaseModel]:
    """Schema del router. Il nome dell'esperto è un testo libero (elenco nella descrizione) e lo correggiamo NOI:
    con l'enum era Groq a rifiutare la risposta (errore 400 e secondo tentativo, ~1-2 s) per un refuso come
    "comunicaciones" o un campo dimenticato. Qui: etichetta, maiuscole, sinonimi noti e refusi (difflib) vengono
    ricondotti al nome giusto; un nome irriconoscibile resta com'è e il router lo scarta."""
    import difflib
    from pydantic import BeforeValidator, create_model
    from typing import Annotated
    lookup = {n.lower(): n for n in names}
    lookup.update({(lbl or "").lower(): n for n, lbl in (labels or {}).items() if lbl})
    lookup.update({a: n for a, n in ALIASES.items() if n in names})

    def norm(v):
        if not isinstance(v, str):
            return v
        k = v.strip().lower().replace(" ", "_")
        if k in lookup or k.replace("_", " ") in lookup:
            return lookup.get(k) or lookup[k.replace("_", " ")]
        close = difflib.get_close_matches(k, list(lookup), n=1, cutoff=0.75)
        return lookup[close[0]] if close else v
    Name = Annotated[str, BeforeValidator(norm)]
    assignment = create_model(
        "Assignment",
        expert=(Name, Field(description="Nome esatto di UN esperto, uno tra: " + ", ".join(names))),
        task=(str, Field(default="", description="Cosa deve fare l'esperto per questa richiesta, in una frase")))
    # Qwen su Groq a volte scrive un incarico singolo {...} invece della lista [{...}], o la lista come testo con
    # dei residui ("</Cat"): con il solo `list` Groq rifiuta (400) e capita anche due volte di fila. Lo schema
    # accetta anche oggetto e testo, e coerce_assignments li riporta a una lista.
    Assignments = Annotated[list[assignment] | assignment | str, BeforeValidator(coerce_assignments)]
    return create_model("Route", assignments=(Assignments, Field(
        default_factory=list,
        description="Array JSON degli esperti da coinvolgere (lavorano in parallelo), di solito con un solo "
                    "elemento, al massimo tre. Array vuoto = risponde Alfred")))


def coerce_assignments(v):
    """Riporta a lista: oggetto singolo → [oggetto]; testo → JSON estratto (anche con residui intorno);
    {"assignments": [...]} annidato → la lista. Testo illeggibile → lista vuota (scatta il secondo tentativo)."""
    if v is None:
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, dict):
        if "assignments" in v and "expert" not in v:
            return coerce_assignments(v["assignments"])
        return [v]
    if isinstance(v, str):
        import json
        t = v.strip()
        candidates = [t]
        for open_, close in (("[", "]"), ("{", "}")):
            i, j = t.find(open_), t.rfind(close)
            if 0 <= i < j:
                candidates.append(t[i:j + 1])
        for c in candidates:
            try:
                return coerce_assignments(json.loads(c))
            except (ValueError, TypeError):
                continue
        log.warning("Router: assegnazioni illeggibili scartate: %r", t[:200])
        return []
    return v


class MemoryItem(BaseModel):
    text: str = Field(description="Il ricordo in una frase autonoma in terza persona, es. 'Preferisce allenarsi la sera'")
    domain: Literal["general", "nutrition", "training", "concierge"]
    kind: Literal["preference", "fact", "event", "feedback"]


class ProfilePatch(BaseModel):
    name: str | None = None
    sex: Literal["M", "F"] | None = None
    age: int | None = None
    height_cm: int | None = None
    weight_kg: float | None = None
    activity_level: Literal["sedentario", "leggero", "moderato", "intenso", "molto_intenso"] | None = None
    goal: Literal["dimagrimento", "mantenimento", "ipertrofia"] | None = None
    diet: str | None = Field(default=None, description="es. onnivoro, vegetariano, vegano")
    allergies: list[str] = Field(default_factory=list)
    dislikes: list[str] = Field(default_factory=list)
    injuries: list[str] = Field(default_factory=list)
    training_level: Literal["principiante", "intermedio", "avanzato"] | None = None
    training_days: list[str] = Field(default_factory=list, description="Giorni disponibili, es. ['MON','WED','FRI']")
    equipment: list[str] = Field(default_factory=list, description="es. palestra, manubri, corpo libero")
    wake_time: str | None = None
    city: str | None = Field(default=None, description=(
        "Città in cui l'utente ABITA, solo se lo dice esplicitamente ('abito a…', 'vivo a…'). "
        "MAI città cercate, visitate o di viaggio (es. 'cerca un ristorante a Siena' NON è la sua città)."))
    budget: str | None = None


class Learned(BaseModel):
    profile: ProfilePatch = Field(default_factory=ProfilePatch,
                                  description="SOLO dati detti esplicitamente dall'utente in questo scambio")
    memories: list[MemoryItem] = Field(default_factory=list,
                                       description="Ricordi utili in futuro (0-3). Vuoto se non c'è nulla di nuovo")
    forget: list[str] = Field(default_factory=list,
                              description="Cose che l'utente chiede di dimenticare o che non sono più vere")


@dataclass
class ExpertResult:
    name: str
    label: str
    message: str
    domain: str | None = None
    plan_action: str = "none"
    out: dict | None = None          # ExpertOut serializzato (per i piani)
    error: str | None = None
    trace: dict | None = None        # cosa ha visto e fatto l'esperto (traces.py): dati per l'addestramento

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class Brain(Protocol):
    async def route(self, history: Sequence[BaseMessage], ctx: str) -> Route: ...
    async def run_expert(self, name: str, task: str, history: Sequence[BaseMessage], ctx: str) -> ExpertResult: ...
    async def chat(self, history: Sequence[BaseMessage], ctx: str) -> str: ...
    async def learn(self, user_text: str, reply: str, profile: str, today: str | None = None) -> Learned: ...
    async def compose(self, skill: str, instruction: str, data: str) -> str: ...
    async def recipe(self, title: str, detail: str | None, kcal: int | None, profile: str) -> RecipeOut: ...
    async def coach(self, session: dict, summary: dict) -> str: ...
    async def exercise(self, title: str, detail: str | None, profile: str) -> ExerciseOut: ...


# ---------------------------------------------------------------------------
# Progetti dell'Officina: parole che li indicano senza dubbi. Un progetto su battito, passi o sonno (un bracciale,
# un sensore cardiaco) parla di salute ma è un oggetto da costruire: va all'Officina, non al Personal Trainer.
# ---------------------------------------------------------------------------
PROJECT_CUE = re.compile(r"\b(?:progett[oi]|officina|firmware|esp32|arduino|pcb|stampa(?:re|nte)? 3d|modell[oi] 3d|"
                         r"cad|prototip\w*|distinta base|bionny)\b", re.I)
# chiede di VEDERE o COSTRUIRE l'oggetto (modello, disegno, ologramma, file): è lavoro dell'Officina, anche se
# il resto della frase parla di calcoli o di prodotti esistenti
BUILD_CUE = re.compile(r"\b(?:cad|ologramm\w*|render\w*|modell[oi] 3d|in 3d|3d|stl|step|dxf|disegn\w* (?:tecnic|quotat|cad)\w*|"
                       r"vista quotata|crea(?:mi)? il modello|fammi vedere (?:il|l'|come)|prova(?:rlo|re)? addosso)\b", re.I)
_BODY_CUE = re.compile(r"\b(?:corpo|scansion\w*|avatar|grass[oa]|massa magra|addominali|fisico)\b", re.I)
_TRAINING_CUE = re.compile(r"\b(?:scheda|allenament\w*|eserciz\w*|ripetizion\w*|palestra|workout|corsa|"
                           r"programma di allenamento|massa muscolare|dimagr\w*|dieta|calori\w*|pasti?)\b", re.I)
_HEALTH = {"personal_trainer", "nutritionist"}


def project_guard(text: str, route: "Route", experts: set[str]) -> "Route":
    """Se il messaggio parla chiaramente di un progetto e lo smistamento ha scelto solo Personal Trainer o
    Nutrizionista, il messaggio va all'Officina (o anche all'Officina, se parla davvero anche di allenamento)."""
    if "officina" not in experts or not text or not (PROJECT_CUE.search(text) or BUILD_CUE.search(text)):
        return route
    if _BODY_CUE.search(text) and not re.search(r"\bprogett", text, re.I):
        return route                     # "il mio corpo in 3D", "scansione": è il Personal Trainer
    chosen = [a.expert for a in route.assignments]
    if "officina" in chosen:
        return route
    if BUILD_CUE.search(text) and not set(chosen) & _HEALTH:
        # "fammi il CAD / l'ologramma degli occhiali": l'Officina lo costruisce; un ingegnere scelto resta per i calcoli
        log.info("Smistamento corretto: modello/CAD → officina (era %s)", chosen or "alfred")
        return Route(assignments=[*route.assignments, Assignment(expert="officina", task=text)])
    if not chosen or set(chosen) <= _HEALTH:
        keep = [a for a in route.assignments if _TRAINING_CUE.search(text)]
        log.info("Smistamento corretto: progetto → officina (era %s)", chosen or "alfred")
        return Route(assignments=[*keep, Assignment(expert="officina", task=text)])
    return route


_MOVE_CUE = re.compile(r"\b(?:spost\w*|anticip\w*|posticip\w*|rimand\w*|cambi\w* (?:giorno|orario|ora)|"
                       r"non (?:posso|riesco)|salt\w*)\b", re.I)
_SESSION_CUE = re.compile(r"\b(?:allenament\w*|palestra|workout|sessione|scheda|corsa|pesi|leg day|upper|lower)\b", re.I)


def training_guard(text: str, route: "Route", experts: set[str]) -> "Route":
    """Spostare un allenamento del programma si fa sulla SCHEDA (Personal Trainer), non in calendario: se lo
    smistamento ha scelto solo l'Agenda, passa al Personal Trainer."""
    if "personal_trainer" not in experts or not text or not (_MOVE_CUE.search(text) and _SESSION_CUE.search(text)):
        return route
    chosen = [a.expert for a in route.assignments]
    if "personal_trainer" in chosen:
        return route
    if not chosen or set(chosen) <= {"agenda"}:
        log.info("Smistamento corretto: spostare un allenamento → personal_trainer (era %s)", chosen or "alfred")
        return Route(assignments=[Assignment(expert="personal_trainer", task=text)])
    return route


# ---------------------------------------------------------------------------
# Composizione dei messaggi (ordine pensato per la cache dei prefissi di Groq)
#   [system: skill, statica] → [cronologia, cresce in coda] → [ultimo messaggio + contesto del turno]
# ---------------------------------------------------------------------------
_TAGS = re.compile(r"^\s*(?:\[[A-Za-zÀ-ÿ_ /-]{2,30}\]\s*)+", re.M)


# traccia della risposta diretta di Alfred: la imposta chat(), la legge il nodo "alfred" del grafo nello stesso
# task asyncio (una ContextVar, perché il cervello è condiviso tra utenti e turni in parallelo)
import contextvars  # noqa: E402
CHAT_TRACE: contextvars.ContextVar[dict | None] = contextvars.ContextVar("alfred_chat_trace", default=None)


def make_trace(prompt: str, name: str, model: str, messages: Sequence[BaseMessage]) -> dict:
    """Quello che serve per ripetere il turno in addestramento: prompt, modello, messaggi (con tool) serializzati."""
    from langchain_core.messages import messages_to_dict
    return {"prompt": prompt, "prompt_name": name, "model": model, "messages": messages_to_dict(list(messages))}


def clean_reply(text: str) -> str:
    """Toglie etichette tra quadre all'inizio delle righe ("[ROUTER][TUTOR] …", "[Nutrizionista] …"): sono
    residui interni che il modello a volte copia. Le quadre dentro una frase (link markdown, [1]) restano."""
    return _TAGS.sub("", text).strip()


def render_history(history: Sequence[BaseMessage], labels: dict[str, str], limit: int) -> list[BaseMessage]:
    out: list[BaseMessage] = []
    for m in list(history)[-limit:]:
        if isinstance(m, HumanMessage):
            out.append(HumanMessage(content=str(m.content)))
        elif isinstance(m, AIMessage) and m.content:
            # niente "[Tutor] …" nel testo: i modelli imitavano lo schema e scrivevano "[ROUTER][TUTOR] …"
            out.append(AIMessage(content=clean_reply(str(m.content))))
    while out and not isinstance(out[0], HumanMessage):  # la cronologia deve iniziare con l'utente
        out.pop(0)
    return out


def with_turn_context(history: list[BaseMessage], ctx: str, task: str | None = None) -> list[BaseMessage]:
    """Aggiunge contesto e incarico all'ultimo messaggio dell'utente (non vengono salvati nella cronologia)."""
    if not history or not isinstance(history[-1], HumanMessage):
        history = [*history, HumanMessage(content="(continua)")]
    extra = []
    if task:
        extra.append(f"[Incarico da Alfred] {task}")
    extra.append(f"[Contesto, non visibile all'utente]\n{ctx}")
    last = HumanMessage(content=f"{history[-1].content}\n\n---\n" + "\n\n".join(extra))
    return [*history[:-1], last]


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content).strip()
    return str(content).strip()


# ---------------------------------------------------------------------------
# Formatter: risposta dell'esperto → ExpertOut con output strutturato
# ---------------------------------------------------------------------------
FORMAT_INSTRUCTION = (
    "Converti la tua risposta qui sopra nell'oggetto JSON richiesto, senza aggiungere nulla di nuovo.\n"
    "- message: il messaggio per la chat (breve, in italiano, NON ripetere tutti i pasti o gli esercizi).\n"
    "- plan_action: 'create' se hai preparato un programma nuovo completo, 'update' se hai modificato il "
    "programma attuale, 'none' se hai solo risposto o fatto una domanda.\n"
    "- create → plan con TUTTI i 7 giorni (MON…SUN) e tutte le voci.\n"
    "- update → per aggiungere, togliere o sostituire singole voci usa item_ops (le altre voci restano intatte); "
    "replace_days solo se hai rifatto un giorno intero, e allora il giorno va scritto COMPLETO con tutte le voci "
    "che restano.\n"
    "- Se nella tua risposta hai chiesto conferma o un chiarimento senza cambiare nulla → 'none'.\n"
    "- Usa null per i campi che non servono. Orari HH:mm, date yyyy-MM-dd."
)


class StructuredFormatter:
    """JSON vincolato dallo schema: json_schema strict se il modello lo supporta (Qwen 3.8, GPT-OSS),
    altrimenti json_schema best-effort con ripiego su JSON mode. Nessun tool nella stessa chiamata
    (Groq non combina tool e structured outputs)."""

    def __init__(self, settings, llm=None):
        from model_profiles import profile_for
        prof = profile_for(settings.model)
        self.strict = prof.strict_json
        if llm is None:
            from langchain_groq import ChatGroq
            kwargs: dict[str, Any] = {}
            if prof.fast_reasoning_effort:  # niente ragionamento: deve solo trascrivere in JSON
                kwargs["reasoning_effort"] = prof.fast_reasoning_effort
            # un piano di 7 giorni in JSON può superare gli 8k token
            from .usage import meter
            llm = ChatGroq(model=settings.model, temperature=0.2, max_tokens=max(settings.max_tokens, 14000),
                           max_retries=2, **kwargs, **meter("formattazione"))
        self.llm = llm

    async def parse(self, model, messages: list[BaseMessage]):
        """Oggetto `model` (pydantic) generato con json_schema (strict se supportato)."""
        schema = _strict_schema(model)
        fmt = {"type": "json_schema", "json_schema": {"name": model.__name__, "schema": schema, "strict": self.strict}}
        try:
            raw = await self.llm.bind(response_format=fmt).ainvoke(messages)
            return model.model_validate_json(_json_block(_text(raw.content)))
        except Exception as e:
            if self.strict:
                raise
            log.info("json_schema non riuscito (%s): ripiego su JSON mode", e)
            last = messages[-1]
            msgs = [*messages[:-1], HumanMessage(content=f"{last.content}\n\nRispondi SOLO con un oggetto JSON "
                                                         f"conforme a questo schema:\n{json.dumps(schema, ensure_ascii=False)}")]
            raw = await self.llm.bind(response_format={"type": "json_object"}).ainvoke(msgs)
            return model.model_validate_json(_json_block(_text(raw.content)))

    async def expert_out(self, conversation: list[BaseMessage], problems: list[str] | None = None) -> ExpertOut:
        instruction = FORMAT_INSTRUCTION
        if problems:
            instruction += "\n\nCorreggi anche questi problemi del programma:\n- " + "\n- ".join(problems)
        msgs = [*conversation, HumanMessage(content=instruction)]
        schema = _strict_schema(ExpertOut)
        fmt = {"type": "json_schema", "json_schema": {"name": "ExpertOut", "schema": schema, "strict": self.strict}}
        try:
            raw = await self.llm.bind(response_format=fmt).ainvoke(msgs)
            return ExpertOut.model_validate_json(_json_block(_text(raw.content)))
        except Exception as e:
            if self.strict:
                raise
            log.info("json_schema non riuscito (%s): ripiego su JSON mode", e)
            msgs[-1] = HumanMessage(content=instruction + "\n\nRispondi SOLO con un oggetto JSON conforme a "
                                                          "questo schema:\n" + json.dumps(schema, ensure_ascii=False))
            raw = await self.llm.bind(response_format={"type": "json_object"}).ainvoke(msgs)
            return ExpertOut.model_validate_json(_json_block(_text(raw.content)))


def _strict_schema(model) -> dict:
    """Schema per json_schema strict: tutti i campi obbligatori (nullable), niente campi extra e senza
    "default", che la modalità strict non accetta."""
    from langchain_core.utils.function_calling import convert_to_json_schema

    def clean(node):
        if isinstance(node, dict):
            return {k: clean(v) for k, v in node.items() if k != "default"}
        if isinstance(node, list):
            return [clean(v) for v in node]
        return node
    return clean(convert_to_json_schema(model, strict=True))


def _json_block(text: str) -> str:
    """Toglie eventuali ```json … ``` o testo attorno all'oggetto."""
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if start >= 0 and end > start else text


# ---------------------------------------------------------------------------
# Implementazione con Groq
# ---------------------------------------------------------------------------

class _Robust:
    """Output strutturato via function calling, con ripiego su json_schema se la chiamata esce malformata."""

    def __init__(self, primary, formatter: StructuredFormatter, model):
        self.primary, self.formatter, self.model = primary, formatter, model

    async def ainvoke(self, msgs):
        try:
            return await self.primary.ainvoke(msgs)
        except Exception as e:  # noqa: BLE001
            if "tool_use_failed" not in str(e):
                raise
            log.info("%s: chiamata di funzione malformata, ripiego su json_schema (%s)", self.model.__name__,
                     str(e)[:160])
            return await self.formatter.parse(self.model, list(msgs))


class GroqBrain:
    def structured(self, model):
        """Estrattore con output strutturato sul modello veloce (es. subscriptions.py), con lo stesso ripiego
        su json_schema del router."""
        from model_profiles import profile_for
        fmt = StructuredFormatter(self.settings, llm=self.fast)
        fmt.strict = profile_for(self.settings.fast_model).strict_json
        from .fallback import guarded
        return _Robust(guarded(self.fast.with_structured_output(model), self._fb_struct(model)), fmt, model)

    def __init__(self, settings, registry, tools: dict[str, list]):
        from langchain.agents import create_agent
        from langchain_groq import ChatGroq

        self.settings = settings
        self.registry = registry
        self.labels = {n: s.label for n, s in registry.skills.items()}
        worker_kwargs: dict[str, Any] = {}
        if settings.reasoning_format:
            worker_kwargs["reasoning_format"] = settings.reasoning_format
        if settings.reasoning_effort:
            worker_kwargs["reasoning_effort"] = settings.reasoning_effort
        from .usage import meter
        self.worker = ChatGroq(model=settings.model, temperature=settings.temperature,
                               max_tokens=settings.max_tokens, max_retries=3, **worker_kwargs, **meter())
        fast_kwargs: dict[str, Any] = {}
        if settings.fast_reasoning_effort:
            fast_kwargs["reasoning_effort"] = settings.fast_reasoning_effort
        self.fast = ChatGroq(model=settings.fast_model, temperature=0, max_tokens=2048, max_retries=2, **fast_kwargs,
                             **meter("smistamento"))
        # modello di riserva (fallback.py): se Groq non risponde, stesso lavoro su un altro fornitore
        from .fallback import FallbackConfig, FallbackMiddleware, guarded, make_llm
        self.fallback_cfg = FallbackConfig()
        fb_worker = make_llm(self.fallback_cfg, temperature=settings.temperature, max_tokens=settings.max_tokens)
        fb_fast = make_llm(self.fallback_cfg, fast=True, temperature=0, max_tokens=2048, agent="smistamento")
        self._fb_worker = fb_worker
        self._mw = [FallbackMiddleware(fb_worker)] if fb_worker is not None else []
        self.worker_call = guarded(self.worker, fb_worker)
        self.fast_call = guarded(self.fast, fb_fast)
        self._fb_struct = (lambda m: fb_fast.with_structured_output(m)) if fb_fast is not None else (lambda m: None)
        if fb_worker is not None:
            log.info("Modello di riserva attivo: %s (%s)", self.fallback_cfg.model, self.fallback_cfg.url)

        # nomi degli esperti elencati nello schema; refusi ed etichette li corregge route_model, i nomi
        # irriconoscibili li scarta route() (con un secondo tentativo se non resta nessun esperto)
        self.route_model = route_model(list(registry.experts), {n: sk.label for n, sk in registry.experts.items()})
        # output strutturato con una chiamata di funzione; se il modello la sbaglia (Qwen su Groq: nome della
        # funzione in minuscolo, XML rotto → "tool_use_failed") ripiega su json_schema, senza tool
        from model_profiles import profile_for
        fast_fmt = StructuredFormatter(settings, llm=self.fast)
        fast_fmt.strict = profile_for(settings.fast_model).strict_json
        self.router = _Robust(guarded(self.fast.with_structured_output(self.route_model),
                                      self._fb_struct(self.route_model)), fast_fmt, self.route_model)
        self.learner = _Robust(guarded(self.fast.with_structured_output(Learned), self._fb_struct(Learned)),
                               fast_fmt, Learned)
        # Gli esperti lavorano con i loro tool e scrivono la risposta in testo. Per nutrizione e allenamento
        # la risposta viene poi convertita in ExpertOut da un "formatter" con output strutturato (json_schema,
        # strict se il modello lo supporta): niente piani enormi dentro una chiamata di funzione, che con
        # alcuni modelli (Qwen su Groq) esce troncata o malformata ("tool_use_failed").
        self.agents = {}
        self._tools = tools           # per gli agenti "di riserva" creati al primo errore (_steady_agent)
        self._steady: dict[tuple[str, str], Any] = {}
        for name, skill in registry.experts.items():
            # tool tolleranti: True/"3"/'["a"]' scritti "alla Python" non fanno più fallire la chiamata su Groq
            self.agents[name] = create_agent(self.worker, tools=lenient_tools(tools.get(name, [])),
                                             system_prompt=skill.prompt, name=name, middleware=self._mw)
        self.formatter = StructuredFormatter(settings)
        # Alfred in prima persona (saluti, cultura generale, attualità): con i tool del sapere se configurati
        chat_tools = tools.get(registry.orchestrator_name, [])
        self.chat_agent = (create_agent(self.worker, tools=lenient_tools(chat_tools),
                                        system_prompt=registry.orchestrator.prompt, name=registry.orchestrator_name,
                                        middleware=self._mw)
                           if chat_tools else None)
        # esperti con un modello nostro (EXPERT_MODELS): stesso prompt e stessi tool, altro motore.
        # Se il server locale è spento o sbaglia, risponde l'agente Groq qui sopra (run_expert / chat).
        self.local_agents: dict[str, Any] = {}
        self.local_names: dict[str, str] = {}
        for name, adapter in (settings.expert_models or {}).items():
            skill = registry.skills.get(name)
            if skill is None:
                log.warning("EXPERT_MODELS: esperto sconosciuto %r ignorato", name)
                continue
            self.local_agents[name] = create_agent(self.local_llm(adapter), tools=lenient_tools(tools.get(name, [])),
                                                   system_prompt=skill.prompt, name=name)
            self.local_names[name] = f"local:{adapter}"
            log.info("Esperto %s: modello locale %s (riserva: Groq %s)", name, adapter, settings.model)

    def local_llm(self, adapter: str):
        """Client OpenAI-compatibile verso vLLM: il nome del modello sceglie l'adattatore LoRA."""
        from langchain_openai import ChatOpenAI

        from .usage import meter
        thinking = bool(getattr(self.settings, "local_llm_thinking", False))
        return ChatOpenAI(base_url=self.settings.local_llm_url, api_key=self.settings.local_llm_key, model=adapter,
                          **meter(provider="locale"),
                          temperature=self.settings.temperature, timeout=self.settings.local_llm_timeout,
                          max_retries=0,
                          # vLLM passa questi argomenti al template di chat del modello (Qwen3.5: enable_thinking)
                          extra_body={"chat_template_kwargs": {"enable_thinking": thinking}})

    def _steady_agent(self, name: str, model: str):
        """Stesso esperto (prompt e tool) su un modello a temperatura bassa: le chiamate ai tool malformate
        ("tool_use_failed", spesso con token spuri dopo la chiamata) nascono quasi sempre dal campionamento."""
        key = (name, model)
        if key not in self._steady:
            from langchain.agents import create_agent
            from langchain_groq import ChatGroq
            kw: dict[str, Any] = {}
            if model == self.settings.model:
                if self.settings.reasoning_format:
                    kw["reasoning_format"] = self.settings.reasoning_format
                if self.settings.reasoning_effort:
                    kw["reasoning_effort"] = self.settings.reasoning_effort
            from .usage import meter
            llm = ChatGroq(model=model, temperature=0.1, max_tokens=self.settings.max_tokens, max_retries=2, **kw,
                           **meter())
            skill = self.registry.skills.get(name)
            prompt = skill.prompt if skill is not None else self.registry.orchestrator.prompt
            self._steady[key] = create_agent(llm, tools=lenient_tools(self._tools.get(name, [])),
                                             system_prompt=prompt, name=name, middleware=self._mw)
        return self._steady[key]

    async def _invoke_agent(self, agent, msgs: list[BaseMessage], name: str) -> dict:
        try:
            return await agent.ainvoke({"messages": msgs})
        except Exception as e:  # noqa: BLE001
            if "tool_use_failed" not in str(e):
                raise
            first = e
        # chiamata a un tool malformata: altri tentativi a temperatura bassa, con un promemoria sul formato,
        # poi (se configurato) sul modello di riserva GROQ_TOOL_FALLBACK_MODEL
        hint = SystemMessage(content="Nelle chiamate ai tool usa JSON valido: booleani true/false minuscoli, "
                                     "numeri senza virgolette, liste come array JSON. Dopo la chiamata non "
                                     "scrivere altro.")
        models = [self.settings.model, self.settings.model]
        if getattr(self.settings, "tool_fallback_model", ""):
            models[-1] = self.settings.tool_fallback_model
        last: Exception = first
        for i, model in enumerate(models, 2):
            log.warning("Esperto %s: chiamata a un tool non valida, tentativo %d su %s (%s)", name, i, model,
                        str(last)[:200])
            try:
                return await self._steady_agent(name, model).ainvoke({"messages": [hint, *msgs]})
            except Exception as e:  # noqa: BLE001
                if "tool_use_failed" not in str(e):
                    raise
                last = e
        raise last

    async def _run_with_fallback(self, name: str, groq_agent, msgs: list[BaseMessage]) -> tuple[dict, str]:
        """Prima il modello locale (se configurato per questo esperto), poi Groq. Ritorna (risultato, modello)."""
        local = self.local_agents.get(name)
        if local is not None:
            try:
                return await self._invoke_agent(local, msgs, name), self.local_names[name]
            except Exception as e:  # noqa: BLE001 — server di casa spento, timeout, errore: decide Groq
                log.warning("Esperto %s: modello locale non disponibile (%s), uso Groq", name, str(e)[:160])
        return await self._invoke_agent(groq_agent, msgs, name), self.settings.model

    # --- router: una sola decisione per turno ---
    # router locale (router_model.py) e registro delle decisioni: collegati all'avvio, entrambi facoltativi
    local_router = None
    route_log = None
    semantic = None        # SemanticRouter: smistamento per significato quando nessuno è scelto

    async def _log_route(self, text: str, experts: list[str], source: str, local, after_question: bool) -> None:
        if self.route_log is None:
            return
        try:
            await self.route_log.add(text, experts, source, local, after_question)
        except Exception:  # noqa: BLE001 — il registro non deve mai fermare una risposta
            log.exception("Registro del router non scritto")

    async def route(self, history, ctx) -> Route:
        last = history[-1] if history else None
        if isinstance(last, HumanMessage) and needs_no_expert(str(last.content)):
            return Route(assignments=[])
        route = await self._route_inner(history, ctx, last)
        text = str(last.content) if isinstance(last, HumanMessage) else ""
        experts = set(self.registry.experts)
        from .routing_cues import ALFRED_OWN, domain_guard
        route = domain_guard(text, training_guard(text, project_guard(text, route, experts), experts), experts)
        if route.assignments or not text or self.semantic is None or ALFRED_OWN.search(text):
            return route
        # ultima rete: nessun esperto e nessuna parola chiave → somiglianza di significato con le frasi di esempio.
        # Non per le risposte a una domanda di Alfred ("sì", "il secondo"): lì conta la cronologia.
        prev = next((m for m in reversed(list(history)[:-1]) if isinstance(m, AIMessage) and m.content), None)
        if prev is not None and str(prev.content).rstrip().endswith("?"):
            return route
        m = await self.semantic.match(text)
        if m is None:
            return route
        log.info("Smistamento corretto (significato): %s, somiglianza %.2f contro %.2f, vicino «%s»",
                 m.experts, m.score, m.none_score, m.neighbour[:60])
        return Route(assignments=[Assignment(expert=e, task=text) for e in m.experts])

    async def _route_inner(self, history, ctx, last) -> Route:
        text = str(last.content) if isinstance(last, HumanMessage) else ""
        prev = next((m for m in reversed(list(history)[:-1]) if isinstance(m, AIMessage) and m.content), None)
        after_question = prev is not None and str(prev.content).rstrip().endswith("?")
        local = None
        if text and self.local_router is not None and self.local_router.active:
            local = await self.local_router.predict(text, after_question)
            if (local is not None and local.confident and self.local_router.decides
                    and project_guard(text, Route(assignments=[Assignment(expert=e, task=text)
                                                               for e in local.experts]),
                                      set(self.registry.experts)).assignments
                    == [Assignment(expert=e, task=text) for e in local.experts]):
                await self._log_route(text, local.experts, "local", local, after_question)
                log.info("Router locale: %s (%.2f)", local.experts or "alfred", local.confidence)
                return Route(assignments=[Assignment(expert=e, task=text) for e in local.experts])
        route = await self._route_llm(history, ctx, last)
        if text:
            await self._log_route(text, [a.expert for a in route.assignments], "llm", local, after_question)
        return route

    async def _route_llm(self, history, ctx, last) -> Route:
        system = (self.registry.orchestrator.body   # il router decide soltanto: il carattere non gli serve
                  + "\n\n# Esperti disponibili\n" + self.registry.catalog()
                  + "\n\n# Compito adesso\nDecidi SOLO chi coinvolgere per l'ULTIMO messaggio dell'utente. "
                    "Nessun esperto SOLO per saluti, ringraziamenti, domande di cultura generale o chiarimenti su una "
                    "risposta già data. Se bisogna cercare, trovare, prenotare, consigliare un posto, leggere o "
                    "modificare dati dell'utente (agenda, posta, piani, spesa, viaggi…) serve l'esperto adatto.")
        from .review import lessons_for
        system += lessons_for("router")   # lezioni sullo smistamento approvate dall'utente (revisione notturna)
        msgs = [SystemMessage(content=system),
                *with_turn_context(render_history(history, self.labels, 8), ctx)]
        try:
            route = await self.router.ainvoke(msgs)
        except Exception as e:  # noqa: BLE001 - un secondo tentativo prima di rispondere senza esperti
            log.warning("Router: risposta non valida, riprovo (%s)", _groq_error(e))
            route = await self.router.ainvoke(msgs)
        valid = self._valid(route, last)
        if not valid:
            # "nessun esperto" (o solo nomi irriconoscibili) per un messaggio che non è un saluto: il modello a volte
            # lo dice per richieste vere ("cosa devo pagare?"). Secondo parere: ~0,5 s solo in questi casi (rari)
            try:
                second = await self.router.ainvoke(msgs)
                valid = self._valid(second, last)
                if valid:
                    log.info("Router: secondo parere con esperti %s", [x.expert for x in valid])
            except Exception as e:  # noqa: BLE001
                log.warning("Router: secondo parere fallito (%s)", _groq_error(e))
        route.assignments = valid[:3]
        return route

    def _valid(self, route, last) -> list:
        """Esperti esistenti, senza doppioni; l'incarico dimenticato diventa la richiesta dell'utente."""
        seen, valid = set(), []
        for a in route.assignments:
            if a.expert not in self.agents:
                log.warning("Router: esperto sconosciuto %r scartato", a.expert)
                continue
            if a.expert in seen:
                continue
            seen.add(a.expert)
            if not a.task.strip() and isinstance(last, HumanMessage):
                a.task = str(last.content)[:300]
            valid.append(a)
        return valid

    async def run_expert(self, name, task, history, ctx) -> ExpertResult:
        skill = self.registry.skills[name]
        msgs = with_turn_context(render_history(history, self.labels, self.settings.history_for_agents), ctx, task)
        result, model = await self._run_with_fallback(name, self.agents[name], msgs)
        res = ExpertResult(name=name, label=skill.label, domain=skill.domain, message="")
        res.trace = make_trace(skill.prompt, name, model, result.get("messages") or [])
        draft = _text(result["messages"][-1].content) if result.get("messages") else ""
        if skill.domain not in ("nutrition", "training"):
            res.message = draft
            return res
        # 2a fase: dalla risposta (e dai risultati dei tool) all'oggetto strutturato
        conv = [SystemMessage(content=skill.prompt), *result["messages"]]
        try:
            structured = await self.formatter.expert_out(conv)
            if structured.plan_action == "create" and structured.plan is not None:
                problems = check_plan(structured.plan, skill.domain)
                if problems:  # una sola correzione se serve
                    log.info("Piano %s da correggere: %s", name, problems)
                    structured = await self.formatter.expert_out(conv, problems=problems) or structured
        except Exception as e:
            log.warning("Formatter %s fallito (%s): rispondo solo con il testo", name, e)
            res.message = draft or "Non sono riuscito a preparare il programma: riprova tra poco."
            return res
        res.message = structured.message.strip() or draft
        res.plan_action = structured.plan_action
        res.out = structured.model_dump()
        return res

    async def chat(self, history, ctx) -> str:
        turn = with_turn_context(render_history(history, self.labels, self.settings.history_for_agents), ctx)
        prompt, name = self.registry.orchestrator.prompt, self.registry.orchestrator_name
        CHAT_TRACE.set(None)
        if self.chat_agent is not None or name in self.local_agents:
            try:
                result, model = await self._run_with_fallback(name, self.chat_agent or self._plain_chat_agent(),
                                                              turn)
                if result.get("messages"):
                    CHAT_TRACE.set(make_trace(prompt, name, model, result["messages"]))
                    return _text(result["messages"][-1].content)
            except Exception as e:  # noqa: BLE001
                if "tool_use_failed" not in str(e):
                    raise
                log.warning("Alfred: chiamata a un tool non valida, rispondo senza tool (%s)", str(e)[:200])
        msgs = [SystemMessage(content=prompt), *turn]
        reply = await self.worker_call.ainvoke(msgs)
        CHAT_TRACE.set(make_trace(prompt, name, self.settings.model, [*turn, reply]))
        return _text(reply.content)

    def _plain_chat_agent(self):
        if getattr(self, "_plain_agent", None) is None:
            from langchain.agents import create_agent
            self._plain_agent = create_agent(self.worker, tools=[], system_prompt=self.registry.orchestrator.prompt,
                                             name=self.registry.orchestrator_name, middleware=self._mw)
        return self._plain_agent

    async def learn(self, user_text, reply, profile, today=None) -> Learned:
        prompt = (
            "Estrai cosa ricordare di questo scambio tra l'utente e il suo maggiordomo Alfred.\n"
            + (f"Oggi è {today}.\n" if today else "") +
            "- profile: solo dati personali detti chiaramente dall'utente (non dedurre, non inventare). "
            "La città del profilo è dove ABITA: mai un posto cercato o di un viaggio.\n"
            "- memories: preferenze, abitudini, eventi o giudizi utili in futuro; niente che sia già nel profilo; "
            "niente dettagli clinici oltre quanto serve per i piani. Un evento (kind=event) SEMPRE con la data "
            "assoluta nel testo ('Il 28/11/2026 ha fatto un colloquio da Acme'), mai 'oggi', 'domani' o senza data. "
            "NON salvare appuntamenti futuri (colloqui, visite, riunioni): stanno in agenda, un ricordo li farebbe "
            "sembrare sempre attuali.\n"
            "- forget: se l'utente chiede di dimenticare qualcosa o dice che non è più vero.\n"
            "Se non c'è nulla di nuovo restituisci campi vuoti.\n\n"
            f"PROFILO ATTUALE:\n{profile}\n\nUTENTE: {user_text}\n\nALFRED: {reply[:1500]}")
        return await self.learner.ainvoke([HumanMessage(content=prompt)])

    async def compose(self, skill, instruction, data) -> str:
        """Testo diretto con la skill indicata (es. briefing programmato), senza tool né cronologia."""
        s = self.registry.skills.get(skill)
        msgs = [SystemMessage(content=s.prompt if s else self.registry.orchestrator.prompt),
                HumanMessage(content=f"{instruction}\n\n[Dati]\n{data}")]
        return clean_reply(_text((await self.worker_call.ainvoke(msgs)).content))

    async def recipe(self, title, detail, kcal, profile) -> RecipeOut:
        skill = self.registry.skills.get("nutritionist")
        msgs = [SystemMessage(content=skill.prompt if skill else "Sei una nutrizionista."),
                HumanMessage(content=(
                    "Scrivi la ricetta di questo pasto del programma, per 1 porzione.\n"
                    "- Usa ESATTAMENTE gli ingredienti e le grammature indicati; puoi aggiungere solo acqua, sale, "
                    "pepe, spezie ed erbe.\n"
                    "- Passaggi brevi e concreti, in ordine, con tempi e fuoco (es. 'cuoci 5 minuti a fuoco medio').\n"
                    "- 1-3 consigli pratici (variante, preparazione in anticipo, conservazione).\n"
                    "- Rispetta allergie e regime alimentare del profilo.\n\n"
                    f"PROFILO:\n{profile}\n\nPASTO: {title}\nALIMENTI: {detail or '(non indicati: proponi tu)'}"
                    + (f"\nKCAL PREVISTE: {kcal}" if kcal else "")))]
        return await self.formatter.parse(RecipeOut, msgs)

    async def exercise(self, title, detail, profile) -> ExerciseOut:
        skill = self.registry.skills.get("personal_trainer")
        msgs = [SystemMessage(content=skill.prompt if skill else "Sei un personal trainer."),
                HumanMessage(content=(
                    "Spiega come si esegue questo esercizio del programma, a una persona che non l'ha mai fatto.\n"
                    "- Posizione di partenza, esecuzione passo per passo, respirazione, errori comuni.\n"
                    "- Una variante più facile e una più difficile.\n"
                    "- Se il profilo indica infortuni o limiti, metti in 'safety' cosa evitare o adattare; "
                    "se un dolore compare, dire di fermarsi.\n"
                    "- Linguaggio semplice, frasi brevi. Niente serie/ripetizioni diverse da quelle del programma.\n\n"
                    f"PROFILO:\n{profile}\n\nESERCIZIO: {title}\nDAL PROGRAMMA: {detail or '(nessun dettaglio)'}"))]
        return await self.formatter.parse(ExerciseOut, msgs)

    async def coach(self, session, summary) -> str:
        skill = self.registry.skills.get("personal_trainer")
        data = {"esercizio": session.get("exercise"), "titolo": session.get("title"), "serie": session.get("sets"),
                "durata_min": summary.get("minutes"), "kcal": summary.get("kcal")}
        msgs = [SystemMessage(content=(skill.prompt if skill else "Sei un personal trainer.")),
                HumanMessage(content="Commenta questa sessione registrata dal coach con fotocamera in 2-3 frasi, "
                                     "in italiano, concrete: cosa è andato bene e UNA correzione prioritaria "
                                     "(usa i 'faults' se presenti). Niente elenchi.\n"
                                     + json.dumps(data, ensure_ascii=False))]
        return _text((await self.fast_call.ainvoke(msgs)).content)
