"""Configurazione da variabili d'ambiente (vedi .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from model_profiles import profile_for, resolve

BASE_DIR = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "si", "sì", "on")


@dataclass(frozen=True)
class Settings:
    # --- Groq ---
    # Modello per gli esperti (testi e piani) e modello per le decisioni veloci (router, estrazione memoria).
    model: str = field(default_factory=lambda: os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b"))
    # modello di riserva quando il principale sbaglia ripetutamente le chiamate ai tool (vuoto = nessuno)
    # tempo massimo di un esperto per un turno (secondi): oltre, si ferma e lo dice
    expert_timeout: float = field(default_factory=lambda: float(os.getenv("EXPERT_TIMEOUT", "300")))
    # ricostruzione 3D del corpo ad alta qualità su un worker GPU (vuoto = solo CPU sul server)
    body_gpu_url: str = field(default_factory=lambda: os.getenv("BODY_GPU_URL", ""))
    body_gpu_token: str = field(default_factory=lambda: os.getenv("BODY_GPU_TOKEN", ""))
    body_gpu_timeout: float = field(default_factory=lambda: float(os.getenv("BODY_GPU_TIMEOUT", "240")))
    tool_fallback_model: str = field(default_factory=lambda: os.getenv("GROQ_TOOL_FALLBACK_MODEL", "").strip())
    fast_model: str = field(default_factory=lambda: os.getenv("GROQ_FAST_MODEL") or os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b"))
    # Parametri di ragionamento: per default dal profilo del modello (model_profiles.py), così si cambia
    # modello cambiando solo il nome. Override nel .env: "auto" = profilo, vuoto = non inviare.
    reasoning_format: str | None = field(default_factory=lambda: resolve(
        "GROQ_REASONING_FORMAT", profile_for(os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")).reasoning_format))
    reasoning_effort: str | None = field(default_factory=lambda: resolve(
        "GROQ_REASONING_EFFORT", profile_for(os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")).reasoning_effort))
    fast_reasoning_effort: str | None = field(default_factory=lambda: resolve(
        "GROQ_FAST_REASONING_EFFORT",
        profile_for(os.getenv("GROQ_FAST_MODEL") or os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")).fast_reasoning_effort))
    temperature: float = field(default_factory=lambda: float(os.getenv("GROQ_TEMPERATURE", "0.5")))
    max_tokens: int = field(default_factory=lambda: int(os.getenv("GROQ_MAX_TOKENS", "8192")))

    # --- percorsi ---
    skills_dir: Path = field(default_factory=lambda: Path(os.getenv("SKILLS_DIR", str(BASE_DIR / "skills"))))
    db_path: str = field(default_factory=lambda: os.getenv("ALFRED_DB", str(BASE_DIR / "alfred.sqlite3")))
    checkpoint_db: str = field(default_factory=lambda: os.getenv("CHECKPOINT_DB", str(BASE_DIR / "groq_memory_database.sqlite")))

    # --- esperti su modelli nostri (vLLM in casa, un adattatore LoRA per esperto; Groq resta di riserva) ---
    # EXPERT_MODELS='{"cuoco": "cuoco", "alfred": "carattere"}'  oppure  cuoco:cuoco,alfred:carattere
    expert_models: dict = field(default_factory=lambda: parse_expert_models(os.getenv("EXPERT_MODELS", "")))
    local_llm_url: str = field(default_factory=lambda: os.getenv("LOCAL_LLM_URL", "http://localhost:8000/v1"))
    local_llm_key: str = field(default_factory=lambda: os.getenv("LOCAL_LLM_KEY", "locale"))
    local_llm_timeout: float = field(default_factory=lambda: float(os.getenv("LOCAL_LLM_TIMEOUT", "45")))
    # Qwen3.5 "pensa" prima di rispondere: più lento, e gli adattatori sono addestrati su risposte dirette
    local_llm_thinking: bool = field(
        default_factory=lambda: os.getenv("LOCAL_LLM_THINKING", "off").lower() in ("1", "on", "true", "yes"))
    # tracce delle risposte e giudizi 👍/👎 (alfred_agents/traces.py): i dati per addestrare gli esperti
    traces: bool = field(default_factory=lambda: os.getenv("TRACES", "on").strip().lower() not in ("off", "0", "no"))

    # --- Officina: ogni progetto anche come cartella di file sul server (project_files.py); vuoto = spento ---
    projects_dir: str = field(default_factory=lambda: os.getenv("PROJECTS_DIR", str(
        Path(os.getenv("ALFRED_DB", str(BASE_DIR / "alfred.sqlite3"))).parent / "progetti")))

    # --- ricerche approfondite (research.py) ---
    research_max_per_day: int = field(default_factory=lambda: int(os.getenv("RESEARCH_MAX_PER_DAY", "5")))
    # biblioteca e corpus degli esperti (meccanica…): aggiornati ogni settimana da scripts/corpus_update.py
    corpus_dir: str = field(default_factory=lambda: os.getenv("CORPUS_DIR", str(
        Path(os.getenv("ALFRED_DB", str(BASE_DIR / "alfred.sqlite3"))).parent / "corpus")))

    # --- router locale (modello nostro, alfred_agents/router_model.py) ---
    router_local: str = field(default_factory=lambda: os.getenv("ROUTER_LOCAL", "shadow").strip().lower())
    router_model_path: str = field(default_factory=lambda: os.getenv("ROUTER_MODEL_PATH") or str(
        Path(os.getenv("ALFRED_DB", str(BASE_DIR / "alfred.sqlite3"))).parent / "router_model.npz"))
    router_threshold: float = field(default_factory=lambda: float(os.getenv("ROUTER_LOCAL_THRESHOLD", "0.85")))
    # smistamento per significato (alfred_agents/semantic_router.py): solo quando il router non sceglie nessuno
    router_semantic: bool = field(default_factory=lambda: os.getenv("ROUTER_SEMANTIC", "on").strip().lower()
                                  not in ("off", "0", "false", "no"))
    router_semantic_threshold: float = field(
        default_factory=lambda: float(os.getenv("ROUTER_SEMANTIC_THRESHOLD", "0.62")))
    router_semantic_margin: float = field(default_factory=lambda: float(os.getenv("ROUTER_SEMANTIC_MARGIN", "0.06")))
    # ingaggio di un esperto in background da parte di Alfred (alfred_agents/delegate.py)
    delegate_timeout: float = field(default_factory=lambda: float(os.getenv("DELEGATE_TIMEOUT", "300")))

    # --- conversazione ---
    history_for_agents: int = field(default_factory=lambda: int(os.getenv("HISTORY_FOR_AGENTS", "12")))
    # cartella dell'APK pubblicato dal CI (predefinita: <cartella del database>/app/android), app_updates.py
    app_updates_dir: str = field(default_factory=lambda: os.getenv("APP_UPDATES_DIR", ""))
    history_kept: int = field(default_factory=lambda: int(os.getenv("HISTORY_KEPT", "60")))
    timezone: str = field(default_factory=lambda: os.getenv("ALFRED_TZ", "Europe/Rome"))
    default_city: str = field(default_factory=lambda: os.getenv("CONCIERGE_DEFAULT_CITY", "Roma"))

    # --- memoria (Qdrant) ---
    qdrant_url: str | None = field(default_factory=lambda: os.getenv("QDRANT_URL") or None)
    qdrant_api_key: str | None = field(default_factory=lambda: os.getenv("QDRANT_API_KEY") or None)
    qdrant_collection: str = field(default_factory=lambda: os.getenv("QDRANT_COLLECTION", "alfred_memories"))
    dense_model: str = field(default_factory=lambda: os.getenv(
        "EMBED_DENSE_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"))
    memory_learning: bool = field(default_factory=lambda: _bool("MEMORY_LEARNING", True))
    proactive: bool = field(default_factory=lambda: _bool("PROACTIVE", True))   # proposte spontanee di Alfred
    memory_top_k: int = field(default_factory=lambda: int(os.getenv("MEMORY_TOP_K", "4")))

    # --- sicurezza ---
    # Elenco "sha256(token)=familyId/memberId" separati da virgola. Genera con: python -m alfred_agents.auth new fam mem
    users: str = field(default_factory=lambda: os.getenv("ALFRED_USERS", ""))
    # SOLO sviluppo: accetta connessioni senza token come utente "dev/dev".
    dev_no_auth: bool = field(default_factory=lambda: _bool("ALFRED_DEV_NO_AUTH", False))
    log_content: bool = field(default_factory=lambda: _bool("ALFRED_LOG_CONTENT", False))

    # --- moduli ---
    vision_enabled: bool = field(default_factory=lambda: _bool("FOOD_ENABLED", True))
    concierge_extractor: str | None = field(default_factory=lambda: os.getenv("CONCIERGE_EXTRACTOR", "groq") or None)


def parse_expert_models(raw: str) -> dict[str, str]:
    """'{"cuoco": "cuoco"}' (JSON) oppure 'cuoco:cuoco,alfred:carattere' → {esperto: nome dell'adattatore}."""
    raw = (raw or "").strip()
    if not raw:
        return {}
    if raw.startswith("{"):
        import json
        return {str(k).strip(): str(v).strip() for k, v in json.loads(raw).items() if str(v).strip()}
    out = {}
    for part in raw.split(","):
        if ":" in part:
            k, v = part.split(":", 1)
            if k.strip() and v.strip():
                out[k.strip()] = v.strip()
    return out
