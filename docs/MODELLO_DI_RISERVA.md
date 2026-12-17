# Modello di riserva: Alfred non resta muto se Groq cade

## Il problema

Tutto passa da Groq: smistamento, esperti, Alfred, estrattori. In caso di errore l'esperto riprovava 3 volte e poi
si arrendeva. Il modello locale (vLLM) fa da riserva solo agli esperti con un adattatore nostro. Se Groq è giù o
ci limita (429), Alfred non risponde.

## La scelta del fornitore: Cerebras

| | Cerebras | Mistral (La Plateforme) | OpenRouter |
|---|---|---|---|
| Conserva prompt e risposte | **no, di default** (zero data retention) | 30 giorni per l'abuso; ZDR su richiesta | dipende dal fornitore che sceglie; ZDR solo se lo imponi a ogni richiesta |
| Addestra sui dati | no | no (contratto) | dipende dal fornitore |
| Dove | USA (clausole contrattuali standard) | UE | vari |
| Velocità | la più alta (circa 1.800 token/s su Qwen 3.8 27B) | normale | dipende |
| Stesso modello di Groq | **sì, Qwen 3.8 27B** | no | sì, ma da fornitori diversi |
| Prezzo (per milione di token) | 0,99 $ ingresso / 1,49 $ uscita (Qwen); 0,35 / 0,75 (gpt-oss-120b) | da 0,10 $ | in base al fornitore |

Ho scelto Cerebras: non tiene niente, è la più veloce e serve lo stesso Qwen 3.8 27B, quindi prompt, tool e
istruzioni si comportano come su Groq. Costa un po' più di Groq, ma interviene solo quando Groq non risponde. Il
limite è che i dati passano dagli USA, come già succede con Groq.

## Come funziona (`alfred-backend/alfred_agents/fallback.py`)

| Pezzo | Cosa fa |
|---|---|
| `FallbackConfig` | legge `FALLBACK_LLM_URL`, `FALLBACK_LLM_KEY`, `FALLBACK_LLM_MODEL`, `FALLBACK_FAST_MODEL`, `FALLBACK_LLM_TIMEOUT`. Senza URL, chiave o modello la riserva è spenta e tutto resta come prima |
| `make_llm` | client `ChatOpenAI` verso la riserva, con 1 tentativo e 40 s di timeout. I consumi vanno al fornitore «riserva» in `usage.py`, dove ci sono anche i prezzi di Cerebras |
| `is_transient(e)` | solo gli errori di **servizio** fanno cambiare fornitore: 429, 5xx, timeout, connessione. Gli errori della richiesta (400, `tool_use_failed`) restano a Groq e ai ripieghi esistenti (`_Robust`, `GROQ_TOOL_FALLBACK_MODEL`) |
| `Breaker` (`BREAKER`, uno per tutto il processo) | dopo 3 errori di servizio in 2 minuti, per 5 minuti si va **diretti** sulla riserva senza provare Groq. Poi si riprova Groq |
| `FallbackMiddleware` | middleware di `create_agent` (`awrap_model_call`): Groq, e se cade la riserva. Agganciato a esperti, Alfred (`chat_agent`, `_plain_agent`) e agenti «stabili» (`_steady_agent`). Non agli esperti con modello locale: la loro riserva è già l'agente Groq |
| `Guarded` / `guarded()` | stessa logica per le chiamate dirette (`brain.worker_call`, `brain.fast_call`) e per l'output strutturato (router, learner, `brain.structured()` usato da abbonamenti e notifiche delle app) |
| `status()` | dice se la riserva è configurata e se è in uso adesso |

Nel log del server compaiono «Modello di riserva attivo: …» all'avvio, «Groq: RateLimitError, rispondo con la
riserva» a ogni passaggio e «Groq non risponde: per 5 minuti uso il modello di riserva» quando scatta
l'interruttore.

## Da fare sul server

1. Crea una chiave su cloud.cerebras.ai: piano Developer, a consumo.
2. Nel `.env` di `/opt/alfred_ai`:
   ```
   FALLBACK_LLM_URL=https://api.cerebras.ai/v1
   FALLBACK_LLM_KEY=csk-...
   FALLBACK_LLM_MODEL=qwen-3.8-27b
   ```
   Controlla il nome esatto del modello nella console di Cerebras: cambia il catalogo spesso.
3. Riavvia `alfred`.

La chiave è controllata da `secrets_audit.py` come le altre.

## Test

`alfred-backend/tests/test_fallback.py`:
- errori di servizio contro errori della richiesta;
- l'interruttore si apre dopo 3 errori in 2 minuti e si richiude dopo 5;
- `Guarded` usa la riserva solo per gli errori di servizio, e diretta quando l'interruttore è aperto;
- il middleware cambia modello;
- senza configurazione niente riserva;
- `GroqBrain` aggancia la riserva quando è configurata;
- un vero `create_agent` con Groq «giù» risponde con la riserva.
