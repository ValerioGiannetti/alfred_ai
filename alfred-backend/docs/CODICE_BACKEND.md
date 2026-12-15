# Il codice del backend di Alfred

> Per seguire il codice **nell'ordine in cui gira** (avvio, connessione, un messaggio dalla domanda alla risposta, chi chiama chi) vedi [`docs/PERCORSO_CODICE_BACKEND.md`](../../docs/PERCORSO_CODICE_BACKEND.md).

Guida al codice del server: cosa fa ogni parte, come scorre una richiesta dall'app alla risposta, dove stanno i dati
e come si aggiunge qualcosa di nuovo. È scritta per chi deve leggere o modificare il codice (circa 27.000 righe di
Python, più di 390 test).

Indice

1. [Panoramica](#1-panoramica)
2. [Struttura delle cartelle](#2-struttura-delle-cartelle)
3. [Avvio del server: `rest_new.py`](#3-avvio-del-server-rest_newpy)
4. [Il protocollo con l'app](#4-il-protocollo-con-lapp)
5. [La sessione: `service.py`](#5-la-sessione-servicepy)
6. [Il cervello: `graph.py` e `brain.py`](#6-il-cervello-graphpy-e-brainpy)
7. [Skill e agenti](#7-skill-e-agenti)
8. [I tool e il contesto del turno](#8-i-tool-e-il-contesto-del-turno)
9. [Dove stanno i dati](#9-dove-stanno-i-dati)
10. [Consenso, sicurezza e privacy](#10-consenso-sicurezza-e-privacy)
11. [Le aree della vita quotidiana](#11-le-aree-della-vita-quotidiana)
12. [L'Officina](#12-lofficina)
13. [Gli ingegneri esperti e l'addestramento](#13-gli-ingegneri-esperti-e-laddestramento)
14. [Il corpo in 3D e gli ologrammi](#14-il-corpo-in-3d-e-gli-ologrammi)
15. [Lavori in background](#15-lavori-in-background)
16. [Contatore dei consumi](#16-contatore-dei-consumi)
17. [Configurazione](#17-configurazione)
18. [Test](#18-test)
19. [Deploy](#19-deploy)
20. [Come aggiungere…](#20-come-aggiungere)

---

## 1. Panoramica

Alfred è un maggiordomo di famiglia: una squadra di agenti specializzati (nutrizionista, personal trainer, agenda,
Officina, ingegneri…) coordinati da un "maggiordomo" che decide chi deve rispondere.

**Tecnologie**

| Cosa | Con che cosa |
|---|---|
| Server web e WebSocket | FastAPI + uvicorn |
| Orchestrazione degli agenti | LangGraph (un grafo senza cicli) + `langchain.agents.create_agent` |
| Modelli linguistici | Groq (gpt-oss-120b e un modello veloce); facoltativo: un endpoint nostro compatibile OpenAI (vLLM in casa o su RunPod) per gli esperti addestrati |
| Dati | SQLite (`aiosqlite`): è la fonte di verità |
| Memoria semantica | Qdrant, ricerca ibrida (vettori densi multilingue con fastembed + BM25, fusi con RRF) |
| Cronologia delle conversazioni | checkpointer SQLite di LangGraph |
| CAD e geometria | build123d/OpenCascade, trimesh, numpy, scipy, scikit-image, OpenCV |
| Notifiche push | Firebase Cloud Messaging (HTTP v1, JWT firmato in casa) |

**Il viaggio di un messaggio**

```
App (Android/desktop)
   │  WebSocket /ws/agent, token Bearer
   ▼
rest_new.py ──► AlfredService.handle()          (service.py: smista per tipo di messaggio)
                    │ chat.message
                    ▼
              on_chat → _run_turn               (contesto del turno: profilo, ricordi, programmi, giornata)
                    │
                    ▼
              grafo LangGraph (graph.py)
                 route ─┬─ nessun esperto ─► alfred (risposta diretta)
                        └─ N esperti in parallelo ─► expert × N ─┐
                                                                 ▼
                                                              finish (cronologia)
                    │ risultati + Turn (effetti raccolti dai tool)
                    ▼
              _deliver: risposte, piani salvati, card, proposte da confermare, dati aggiornati alle app
```

Il grafo **pensa e basta**: non scrive sul database e non parla con l'app. Gli effetti visibili (piani salvati, card,
liste aggiornate, proposte di azioni) li raccolgono i tool in un oggetto `Turn` e li applica la sessione alla fine.

---

## 2. Struttura delle cartelle

```
alfred-backend/
├── rest_new.py              avvio: crea i servizi, li collega, espone HTTP e WebSocket
├── model_profiles.py        impostazioni automatiche per modello Groq (JSON stretto, ragionamento…)
├── alfred_agents/           il cuore: sessione, cervello, agenti, tool, dati
│   ├── body/                scansione del corpo, avatar, ricostruzione 3D dal video
│   ├── cad/                 laboratorio 3D dell'Officina (build123d in sandbox)
│   ├── discovery/           motore di scoperta evolutivo (stile AlphaEvolve) + problemi
│   ├── experts/             ingegneri: formule verificate, corpus, biblioteca, problemi per l'addestramento
│   └── data/                seme del router (router_seed.jsonl)
├── alfred_concierge/        hotel, ristoranti, eventi; prenotazioni con consenso
├── alfred_food/             analisi del cibo da foto (modello vision + database nutrizionale)
├── alfred_google/           OAuth Google, Calendar, Gmail (REST, senza SDK)
├── alfred_training/         calorie bruciate (Compendium) e commento sulle sessioni
├── gpu_worker/              servizio separato per la ricostruzione 3D su GPU a noleggio
├── skills/                  un SKILL.md per agente (prompt, quando usarlo, etichetta)
├── scripts/                 router locale, corpus, export dei dataset, banchi di prova
├── training/                addestramento degli ingegneri (CPT, SFT, GRPO, banco di prova)
├── tests/                   pytest
├── docs/                    guide (questa, Jarvis, ologrammi, esperti, modelli)
└── deploy/, Dockerfile, docker-compose.yml, .env.example
```

---

## 3. Avvio del server: `rest_new.py`

`create_app(services=build_services)` crea l'app FastAPI. `build_services()` è un context manager asincrono che
costruisce tutto, in quest'ordine, e lo chiude in ordine inverso (con `AsyncExitStack`):

1. `Settings()` dal `.env`; `Authenticator` con gli utenti di `ALFRED_USERS`.
2. `Store` (SQLite), checkpointer di LangGraph, `Memory` (Qdrant, o `NullMemory` se non c'è).
3. Servizi esterni facoltativi: concierge, cibo, Google, finanze, meteo, voli/treni, notizie, ricette…
4. Moduli di dominio: casa e spesa, viaggi, studio, Officina (con file su disco), documenti, abitudini di posta…
5. `SkillRegistry` (legge `skills/`), `build_tools()` (assegna i tool a ogni agente), `GroqBrain`, grafo.
6. `AlfredService` (la sessione), poi i collegamenti che servono a più moduli: ricerca approfondita, laboratorio di
   scoperta, CAD in diretta, scansione del corpo, contatore dei consumi, router locale.
7. I lavori in background (vedi [§15](#15-lavori-in-background)).

**Endpoint**

| Metodo e percorso | Cosa fa |
|---|---|
| `GET /health` | stato del server |
| `GET /oauth/google/callback` | ritorno dal consenso Google (salva i token cifrati) |
| `GET /files/cad/{cad_id}/{fname}` | file di un modello 3D dell'Officina (GLB, STL, STEP, PNG), solo del proprietario |
| `GET /files/body/{scan_id}/{fname}` | foto, avatar e tavola di una scansione del corpo, solo del proprietario |
| `GET /usage?days=30&only_me=false` | consumi dei modelli AI |
| `WS /ws/agent` | tutto il resto: il protocollo dell'app |

Gli endpoint di file controllano il token, validano il nome del file con una regex (niente `../`) e rispondono
404 a chi non è il proprietario.

---

## 4. Il protocollo con l'app

`alfred_agents/protocol.py` è lo specchio di `Protocol.kt` dell'app. Ogni frame è:

```json
{"type": "chat.message", "id": "uuid", "ts": 1733750000000, "payload": {...}}
```

`envelope(type, payload, id=None)` costruisce un frame, `error(message, code, domain)` un errore.

**Tipi principali, per area**

| Area | App → server | Server → app |
|---|---|---|
| Chat | `chat.message`, `chat.history.request`, `chat.clear`, `chat.feedback` | `chat.ack`, `chat.typing`, `chat.reply`, `chat.history`, `chat.cleared`, `chat.feedback.result` |
| Piani (dieta, allenamento) | `plan.request`, `plan.confirm`, `plan.progress`, `plan.delete` | `plan.data`, `plan.empty`, `plan.deleted` |
| Azioni con consenso | `action.confirm`, `action.cancel` | `action.proposal`, `action.result` |
| Cibo e corpo | `food.analyze`, `meal.log`, `meal.add`, `body.request`, `body.update`, `bodyscan.run/list/delete` | `food.result`, `body.data`, `bodyscan.result`, `bodyscan.data` |
| Allenamento | `workout.session`, `exercise.request` | `workout.result`, `exercise.data` |
| Ricette | `recipes.request`, `recipes.update`, `recipe.request` | `recipes.data`, `recipe.card`, `recipe.data` |
| Casa | `shopping.request/update`, `pantry.request/update`, `product.lookup` | `shopping.data`, `pantry.data`, `product.data` |
| Viaggi | `trip.request`, `trip.update` | `trip.data` |
| Studio | `study.request`, `study.update` | `study.data` |
| Officina | `projects.request`, `projects.update` | `projects.data`, `cad.progress` |
| Ricerca | `research.request/get/update` | `research.list`, `research.item`, `research.card` |
| Documenti | `documents.request/update` | `documents.data`, `documents.reminder` |
| Google | `google.connect/disconnect/status.request` | `google.auth_url`, `google.status` |
| Resoconti | `reports.request`, `report.generate` | `reports.data`, `report.card` |
| Dispositivo | `device.register`, `device.location`, `health.sync`, `briefing.config` | `device.registered` |
| Consumi | `usage.request` | `usage.data` |
| Concierge | `concierge.*` | `concierge.cards` |
| Varie | `ping`, `proactive.feedback` | `pong`, `error` |

Per aggiungere un messaggio: costante in `protocol.py` e in `Protocol.kt`, un ramo in `AlfredService.handle()`,
un handler `on_…`.

---

## 5. La sessione: `service.py`

È il file più grande (≈1.650 righe). Contiene tre cose.

**`Connection`**: una WebSocket aperta, con l'utente autenticato (`user.id` = `famiglia/membro`, `user.family_id`).
`send()` non solleva mai: se la connessione è caduta restituisce `False`.

**`Hub`**: tutte le connessioni per utente e una coda di ciò che non è stato consegnato.
- `reply(conn, env, durable=True)`: alla connessione che ha chiesto; se è caduta, a un altro telefono dello stesso
  utente; altrimenti in coda, consegnata alla prossima connessione.
- `broadcast(user_id, env)`: a tutti i telefoni dell'utente (es. un piano nuovo).
- `broadcast_family(family_id, env)`: a tutta la famiglia (lista della spesa, dispensa, viaggi condivisi).

**`AlfredService`**: `handle(conn, env)` smista per `type` verso gli handler `on_chat`, `on_plan`, `on_food`,
`on_bodyscan`, `on_usage`… Gli handler lunghi partono con `_spawn()` (task in background, con log degli errori)
così la connessione resta reattiva.

### Un turno di chat (`on_chat`)

1. Risponde subito `chat.ack`. Scarta i doppioni (stesso `id` già elaborato: succede se l'app ritrasmette).
2. Un lock per utente: i messaggi dello stesso utente si elaborano uno alla volta.
3. `chat.typing` con l'agente che sta scrivendo ("Nutrizionista sta scrivendo…").
4. `_run_turn()`:
   - `_context()` compone il **contesto del turno**: data e ora nel fuso dell'utente, profilo, posizione, abitudini
     reali dell'app (ultime settimane), ricordi pertinenti da Qdrant (con la data, "non sono fatti di oggi"),
     stato dei programmi, quadro della giornata; e un contesto **per dominio** (il programma attuale per
     nutrizione e allenamento). Per i messaggi vocali chiede risposte brevi.
   - crea un `Turn` e lo mette nella ContextVar `current_turn` (i tool lo leggono da lì);
   - esegue il grafo in streaming (`stream_mode="updates"`) e raccoglie i risultati degli esperti.
5. `_save_traces()`: salva le tracce per l'addestramento (se `TRACES` non è `off`).
6. `_deliver()`: applica gli effetti del turno, in quest'ordine:
   - per nutrizione e allenamento, salva i piani strutturati (`_apply_plan`);
   - invia ogni risposta come `chat.reply`, passata da `honest_reply()` (vedi sotto);
   - card del concierge e delle ricette;
   - dati cambiati: spesa e dispensa (alla famiglia), studio, progetti, viaggi;
   - le **proposte di azioni** da confermare (`action.proposal`), in coda se il telefono è scollegato;
   - i piani, a tutti i telefoni dell'utente.
7. In background, `_learn()`: dal messaggio e dalla risposta estrae fatti da ricordare e aggiornamenti del profilo.

**`honest_reply(text, turn)`**: se un agente scrive "eliminato", "inviato", "prenotato", "fatto"… ma nel turno c'è
un'azione che aspetta ancora la conferma (o che è stata rifiutata), alla risposta si aggiunge un avviso chiaro. Il
modello a volte dice "fatto" anche quando il tool gli ha detto di non farlo: l'utente non deve crederci.

Altre funzioni importanti: `_apply_plan` (converte l'output dell'esperto nel formato dell'app con `plans.py`),
`deliver_discovery` e `deliver_report` (consegne dai lavori in background), `cad_progress` (costruzione 3D in
diretta), `usage_report`.

---

## 6. Il cervello: `graph.py` e `brain.py`

### Il grafo (`graph.py`)

```
START → route ─┬─(nessun esperto)→ alfred ─────────┐
               └─(Send × N, in parallelo)→ expert ─┴→ finish → END
```

- **route**: una sola decisione per turno, `brain.route()`. Se fallisce, risponde Alfred.
- **expert**: ogni esperto scelto gira in parallelo (`Send`), con `asyncio.wait_for(…, EXPERT_TIMEOUT)`; se va oltre
  il tempo, risponde con un messaggio gentile invece di bloccare la chat. Il contesto di dominio si aggiunge solo
  all'esperto di quel dominio.
- **alfred**: risposta diretta del maggiordomo (saluti, cultura generale, domande veloci).
- **finish**: mette le risposte nella cronologia (solo messaggio dell'utente e risposte finali, con lo stesso `id`
  e orario inviati all'app, così la cronologia ripresa non duplica nulla) e la taglia a `HISTORY_KEPT` messaggi.

Lo stato (`State`) ha `messages` (con `add_messages`), `ctx`, `domain_ctx`, `assignments` e `results` (che si
accumulano tra gli esperti paralleli e si azzerano a inizio turno con `RESET`).

### Il cervello (`brain.py`)

`Brain` è l'interfaccia (utile nei test, dove si usa un `FakeBrain`); `GroqBrain` è l'implementazione.

**Smistamento (`route`)**
1. `needs_no_expert()`: saluti e ringraziamenti non coinvolgono nessuno (regole, zero token).
2. **Router locale** facoltativo (`router_model.py`, `ROUTER_LOCAL`): una regressione logistica su n-grammi, decide
   in millisecondi se è sicuro; altrimenti decide il modello.
3. **Router LLM** (`_route_llm`): il modello veloce con il prompt del maggiordomo, il catalogo degli esperti (le
   `description` delle skill) e un output strutturato `Route` (lista di `Assignment{expert, task}`). I nomi
   sbagliati o le etichette al posto dei nomi si correggono (`route_model`, `coerce_assignments`).
4. **`project_guard`**: se il messaggio parla chiaramente di un progetto (progetto, officina, firmware, ESP32,
   modello 3D…) e sono stati scelti solo Personal Trainer o Nutrizionista, va all'Officina. Le frasi sul corpo
   ("il mio corpo in 3D", "scansione") restano al Personal Trainer.
5. Ogni decisione finisce nel registro del router (`router_log`), materiale per riaddestrare il router locale.

**Esperti (`run_expert`)**
- Ogni esperto è un agente `create_agent(modello, tools, system_prompt=skill.prompt, name=…)`.
- I messaggi sono composti per sfruttare la **cache dei prefissi** di Groq: prompt della skill (fisso) →
  cronologia (cresce in coda) → ultimo messaggio con contesto e incarico (`with_turn_context`).
- `_run_with_fallback`: se per quell'esperto c'è un **modello nostro** (`EXPERT_MODELS`, endpoint `LOCAL_LLM_URL`,
  il nome del modello sceglie l'adattatore LoRA), prova quello; se è spento o sbaglia, risponde Groq.
- `_invoke_agent`: se Groq risponde `tool_use_failed` (chiamata a un tool malformata), riprova due volte con un
  agente "stabile" (`_steady_agent`, temperatura 0,1), l'ultima sul modello di riserva
  (`GROQ_TOOL_FALLBACK_MODEL`).
- **Due fasi per nutrizione e allenamento**: l'esperto lavora con i tool e scrive in testo; poi uno
  `StructuredFormatter` converte la risposta nell'oggetto `ExpertOut` (piano, azione create/update) con
  `json_schema` (stretto se il modello lo supporta). Così i piani grandi non passano da una chiamata di funzione,
  che con alcuni modelli si tronca.
- `_Robust`: per router e apprendimento, se l'output strutturato con tool fallisce, ripiega su `json_schema`.

Altre funzioni: `chat` (risposta diretta), `learn` (ricordi e profilo), `compose` (testi da dati, es. resoconti),
`recipe`, `exercise`, `coach`.

**Tool tolleranti (`lenient.py`)**: i modelli su Groq a volte passano `"True"`, `"3"` o `'["a"]'` come stringhe;
`lenient_tools()` converte gli argomenti al tipo giusto prima della validazione invece di far fallire la chiamata.

**`model_profiles.py`**: per ogni modello Groq sa se supporta JSON stretto, che sforzo di ragionamento usare, ecc.
Basta cambiare `GROQ_MODEL` nel `.env`.

---

## 7. Skill e agenti

Ogni cartella in `skills/` con un `SKILL.md` è un agente (`skills.py`, `SkillRegistry`):

```markdown
---
name: officina
label: Officina
domain: officina
description: QUANDO usarlo (lo legge il router: va scritta con cura)
---
Prompt dell'agente…
```

- `references/*.md`: approfondimenti. Se in tutto sono meno di 6.000 caratteri si includono nel prompt; se sono di
  più restano fuori e l'agente li legge con il tool `read_reference` quando servono (risparmio di token).
- `skills/_carattere.md`: lo stile comune (Jarvis: "Lei", "signore"), messo in testa a ogni prompt: è un prefisso
  stabile, quindi va in cache.
- `skills/alfred/SKILL.md` è il maggiordomo: risposte dirette e **regole di smistamento** (esempi e casi ambigui).

| Skill | Etichetta | Dominio | Cosa fa |
|---|---|---|---|
| alfred | Alfred | — | maggiordomo, risposte dirette, smistamento |
| nutritionist | Nutrizionista | nutrition | piani alimentari, macro, ricette |
| personal_trainer | Personal Trainer | training | programmi di allenamento, scansione del corpo |
| cuoco | Cuoco | cuoco | ricette, ricettario di famiglia |
| spesa | Spesa | spesa | lista della spesa condivisa |
| casa | Casa | casa | dispensa, scadenze di casa |
| agenda | Agenda | agenda | Google Calendar (con conferma) |
| comunicazioni | Comunicazioni | comunicazioni | Gmail: cerca, legge, bozze (con conferma) |
| briefing | Briefing | briefing | quadro del giorno, notizie |
| concierge | Concierge | concierge | hotel, ristoranti, eventi, prenotazioni |
| viaggi | Viaggi | viaggi | itinerari, voli, treni, bagagli, documenti |
| istruzione | Tutor | istruzione | percorsi di studio, schede, quiz |
| finanze | Finanze | finanze | lettura dei dati dell'app di finanza (sola lettura) |
| pratiche | Pratiche | pratiche | burocrazia da fonti ufficiali |
| devops | DevOps | devops | server, container, log, certificati, GitHub |
| officina | Officina | officina | progetti, disegni, CAD 3D, scoperta |
| meccanica | Ingegnere meccanico | meccanica | calcoli verificati |
| elettrica | Elettrotecnico | elettrica | circuiti, formule, normative |
| informatica | Informatico | informatica | codice con test, SQL, complessità |
| biochimica | Biochimico | biochimica | soluzioni, cinetica, sequenze |

---

## 8. I tool e il contesto del turno

**`Turn` (`tools.py`)**: lo stato di un turno, in una ContextVar (`current_turn`) perché il cervello è condiviso tra
utenti e turni paralleli. Contiene utente, profilo, fuso orario, città, posizione, famiglia, testo dell'utente, e gli
**effetti** raccolti dai tool: `shopping_changed`, `projects_changed`…, `cards`, `recipe_cards`, `proposals`,
`pending_actions`, `refused_actions`. I tool lo leggono con `_turn()`.

**`build_tools(registry, …)`** restituisce `{nome_skill: [tool]}`. Ogni modulo di dominio espone i suoi tool e una
funzione `configure(...)` chiamata all'avvio (i tool sono funzioni a livello di modulo e trovano lì i servizi).

| Modulo | Tool principali |
|---|---|
| `tools.py` | BMI, macro, ricerca ricette, concierge, prenotazioni, pasti, eliminazione programmi |
| `assistant_tools.py` | calendario e posta (`propose_*` chiedono conferma), briefing |
| `home_tools.py` | spesa, dispensa, ricettario, faccende di casa |
| `travel_tools.py` | viaggi, itinerario, meteo, bagagli, voli, treni |
| `study.py` | percorsi, argomenti, schede, ripasso |
| `projects.py` | progetti, componenti, passi, note, disegni, eliminazione |
| `cad/tools.py` | `cad_build`, `cad_read`, `cad_from_drawing` |
| `discovery/runner.py` | `discovery_start`, `discovery_status`, `discovery_stop` |
| `experts/tools*.py` | formule, travi, circuiti, DNA e proteine, codice con test, SQL, biblioteca |
| `knowledge.py`, `deepweb.py`, `news.py`, `research.py` | Wikipedia, web, banche dati, crawl di siti, notizie, ricerca approfondita |
| `finance.py`, `paperwork.py`, `devops.py` | finanze (lettura), fonti ufficiali, server |
| `body/tools.py` | `body_scans` per trainer e nutrizionista |
| `usage.py` | `ai_costs` per Alfred |

---

## 9. Dove stanno i dati

**SQLite (`ALFRED_DB`)** è la fonte di verità. `Store` (`store.py`) gestisce profilo, impostazioni, piani,
dispositivi; ogni modulo crea le sue tabelle (`CREATE TABLE IF NOT EXISTS` in `setup()`), sulla stessa connessione.

| Area | Tabelle |
|---|---|
| Utente | `profiles`, `user_settings`, `devices`, `events`, `health_daily` |
| Piani e allenamento | `plans`, `trainings` |
| Casa | `shopping`, `pantry`, `home_tasks`, `recipes` |
| Viaggi | `trips`, `trip_items`, `trip_checklist`, `travel_docs` |
| Studio | `study_paths`, `study_topics`, `study_cards`, `study_log` |
| Officina | `projects`, `project_parts`, `project_steps`, `project_notes`, `project_drawings`, `project_cad`, `project_cad_files` |
| Scoperta | `discovery_runs`, `discovery_programs` |
| Corpo | `body_scans`, `body_scan_files` |
| Documenti e posta | `documents`, `mail_seen`, `mail_sync`, `google_tokens` |
| Ricerca e resoconti | `researches`, `monthly_reports` |
| Addestramento | `traces`, `trace_prompts`, `router_log` |
| Varie | `ai_usage`, `quota`, `kv_cache`, `cache`, `usda` |

**Checkpointer (`CHECKPOINT_DB`)**: la cronologia della chat per utente (`thread_id` = id utente).

**Qdrant (`memory.py`)**: i ricordi (`Memory.search` con filtri per utente) e la biblioteca degli esperti
(collection separata `expert_library`). Se Qdrant non è configurato si usa `NullMemory` e tutto funziona lo stesso.

**File su disco**
- `PROJECTS_DIR` (`/progetti` nel container): ogni progetto dell'Officina è una cartella (README, distinta base CSV,
  note, disegni SVG, codice, modelli 3D, scoperte), da prendere con scp, rsync o VS Code Remote
  (`project_files.py`).
- `CORPUS_DIR`: i testi degli ingegneri, i tuoi PDF in `corpus/<disciplina>/miei/`.

---

## 10. Consenso, sicurezza e privacy

**Azioni con consenso (`actions.py`)**: tutto ciò che esce da Alfred o non si annulla (email, eventi in calendario,
prenotazioni, eliminazioni, riavvio di container) passa da `ActionManager.propose()`. Il tool non esegue: crea una
`PendingAction` con la funzione da eseguire, l'app mostra una card, l'utente tocca **Conferma**
(`action.confirm`) e solo allora si esegue. Le proposte scadono dopo 10 minuti; una scaduta non esegue.
`_propose()` in `assistant_tools.py` è la scorciatoia usata da tutti i domini.

**Eliminazioni**: i tool di eliminazione controllano che il messaggio dell'utente contenga davvero una parola come
"elimina" o "cancella" (`DELETE_WORDS`); se no rifiutano. Il progetto intero chiede anche la conferma nell'app.

**Altre regole**
- Autenticazione: token Bearer per utente (`auth.py`, se ne salva solo l'hash in `ALFRED_USERS`).
- I **documenti personali** (`documents.py`) non vengono mai importati dai moduli che parlano con i modelli; un test
  lo verifica.
- I dati di salute arrivano ai modelli solo se l'utente lo ha permesso nell'app.
- Le **foto del corpo** restano sul server: ridotte, senza EXIF, scaricabili solo con il token del proprietario,
  cancellabili.
- Finanze: sola lettura, nessun pagamento possibile.
- **Chiavi (`secrets_audit.py`)**: impronte (mai i valori) di ogni chiave configurata, età, chiavi segnate come
  esposte, chiavi o forme di chiavi nei log dei container; i problemi entrano negli allarmi DevOps. Guida alla
  rotazione: `docs/CHIAVI.md`.
- Esecuzione di codice generato (CAD, scoperta, codice dell'informatico): processi separati, controllo dell'AST con
  una lista di moduli permessi, limiti di CPU, memoria e dimensione dei file, niente rete né file arbitrari.
- `TRACES=off` disattiva le tracce; l'export per l'addestramento esclude le pratiche e anonimizza (`sft.py`).
- Sicurezza tecnica: i calcoli dell'Officina e degli ingegneri sono predimensionamenti; per strutture, impianti
  elettrici (CEI 64-8, DM 37/08) e laboratorio servono un professionista abilitato e le regole di biosicurezza
  (scritte nelle skill).

---

## 11. Le aree della vita quotidiana

| Area | File | Note |
|---|---|---|
| Piani di dieta e allenamento | `plans.py` | schema `ExpertOut`/`PlanOut`, modifiche mirate (`apply_update`), conversione per l'app, controlli (`check_plan`) |
| Cibo da foto | `alfred_food/` | vision (Groq, Gemini, OpenAI, Anthropic con riserva) → componenti e grammi → valori per 100 g (tabella locale → USDA, con cache) |
| Allenamento | `alfred_training/` | calorie con i MET del Compendium 2024, commento a regole sulla sessione |
| BMI e fabbisogno | `bmi.py`, `service.kcal_need` | in codice, zero token |
| Ricette | `recipes.py`, `cookbook.py` | Spoonacular con quota giornaliera; ricettario di famiglia |
| Casa | `household.py`, `home_tools.py`, `products.py` | spesa e dispensa condivise, scadenze, codici a barre (Open Food Facts) |
| Agenda e posta | `alfred_google/`, `assistant_tools.py`, `attachments.py`, `mail_habits.py` | OAuth con PKCE e token cifrati; abitudini di posta e disiscrizioni |
| Concierge | `alfred_concierge/` | Google Places, Ticketmaster, eventi dal web; prenotazioni su consenso |
| Viaggi | `trips.py`, `travel_tools.py`, `transport.py`, `weather.py` | itinerario, bagagli, documenti con scadenza, voli e treni |
| Studio | `study.py` | percorsi, schede di ripasso (Leitner), quiz |
| Finanze | `finance.py`, `finance_mock.py` | contratto in `docs/finance_api.yaml`, server finto per le prove |
| Pratiche | `paperwork.py` | ricerca solo su siti istituzionali |
| DevOps | `devops.py` | risorse, container, log, certificati, traffico respinto, GitHub, riavvio con conferma |
| Sapere e ricerca | `knowledge.py`, `deepweb.py`, `news.py`, `research.py` | sempre con le fonti; la ricerca approfondita lavora minuti in background e consegna un rapporto |
| Giornata | `overview.py`, `briefing.py`, `proactive.py`, `advisor.py`, `habits.py`, `health.py` | quadro della giornata, briefing, suggerimenti al momento giusto |
| Documenti | `documents.py` | scadenze e promemoria (mai ai modelli) |
| Resoconti mensili | `monthly.py` | nutrizionista, trainer e tutor scrivono com'è andato il mese |
| Notifiche | `fcm.py` | push con Firebase |

---

## 12. L'Officina

**Progetti (`projects.py`)**: classe `Projects` (componenti con datasheet e prezzi, passi, note e codice, disegni,
modelli 3D) e i tool. Ogni modifica aggiorna la cartella su disco (`project_files.py`) e segna
`turn.projects_changed`, così l'app riceve `projects.data`.

**Disegni (`drawings.py`, `wearable.py`)**: SVG generati da specifiche strutturate, non disegnati dal modello:
- `render_wiring` (collegamenti), `render_blocks` (schema a blocchi), `render_sketch` (vista quotata),
  `render_product` (design del prodotto);
- `wearable.py`: il bracciale a capsula. `expand_band(spec)` controlla le misure (lo stack di componenti deve stare
  nella capsula) e produce le viste; `band_cad_script(spec)` trasforma lo stesso design in uno script CAD.

**Laboratorio 3D (`cad/`)**
- `engine.py`: il modello scrive uno script **build123d**; `check()` analizza l'AST (moduli e attributi
  permessi), `run()` lo esegue in un processo figlio con limiti (CPU 75 s, memoria 3 GB, file 200 MB), esporta un
  STL per pezzo e lo STEP dell'assemblato, segnala le interferenze tra pezzi.
- `render.py`: render PNG senza GPU (algoritmo del pittore con suddivisione), tavola con 5 viste, GLB per il visore
  (convertito da Z in alto a Y in alto), controlli di stampabilità, massa per materiale.
- `tools.py`: `cad_build` (salva il modello nel progetto come nuova versione e tiene la precedente in
  `versione_precedente.glb`), `cad_read`, `cad_from_drawing` (dai disegni al modello, automatico per il bracciale).
  Durante la costruzione invia `cad.progress` (`building` → `done`/`failed`): l'app mostra l'ologramma "in
  costruzione".

**Pacchetto per il negozio di stampa (`cad/printpack.py`)**: a ogni `cad_build` anche `stampa.zip` (un STL per
pezzo già orientato e appoggiato sul piano, un 3MF con i pezzi sul piatto, lo STEP, un LEGGIMI) e
`scheda_stampa.pdf` (materiale, colori, misure, massa, supporti, impostazioni consigliate, viste). Si condividono
dall'app.

**Circuito stampato (`pcb.py`)**: `project_pcb` trasforma lo schema dei collegamenti in un progetto KiCad
(con `kiutils`): schematico con un simbolo per componente ed etichette di rete sui pin, scheda con contorno,
impronte generate in codice (pettini a passo 2,54 anche a due file distanti per i moduli, SMD 0805/0603, JST-PH),
reti assegnate ai pad, libreria `Alfred.pretty`/`Alfred.kicad_sym` con le tabelle delle librerie, anteprima SVG,
`connessioni.csv` e LEGGIMI fino ai Gerber. Il pinout fisico dei moduli arriva dall'agente (dal datasheet); se
manca, la scheda esce con un avviso. Tabella `project_pcb`, file in `pcb/<nome>/` e `GET /files/pcb/{id}.zip`.

**Laboratorio di scoperta (`discovery/`)**, stile AlphaEvolve:
- `engine.py`: `Evolution` con isole, selezione a torneo, "ispirazioni", cinque strategie di mutazione,
  migrazione, stop per pazienza, obiettivo o tempo; `DiscoveryStore` salva corse e programmi.
- `sandbox.py`: esegue i programmi candidati isolati.
- `problems/`: ogni problema ha un **verificatore** in codice nostro che dà il punteggio: `cerchi` (cerchi in un
  quadrato), `staffa` (staffa più leggera verificata con gli elementi finiti di `fem2d.py`, confronto con SIMP),
  `filtro` (filtro LC con valori E24), `rete` (rete di ordinamento).
- `runner.py`: una missione per utente in background; alla fine rapporto, grafico e file nel progetto, notifica.

---

## 13. Gli ingegneri esperti e l'addestramento

**A tempo di esecuzione (`experts/`)**
- Formule verificate in codice: `mech.py` (travi, sezioni, torsione, instabilità, recipienti…), `elec.py` (analisi
  nodale modificata DC/AC, serie E, LED, cavi, batterie, convertitori), `biochem.py` (soluzioni, tamponi,
  Beer-Lambert, Michaelis-Menten con stima dei parametri, Biopython per DNA e proteine).
- `compute.py`: calcolatore sicuro con unità (pint) e matematica simbolica (sympy).
- `tools*.py`: i tool che gli esperti usano; ogni numero passa da qui.
- `library.py`: la biblioteca (Qdrant, ricerca ibrida) costruita dal corpus, con le fonti.

**Il corpus**: `corpus.py` (pulizia, lingua, qualità, doppioni con hash e simhash, pezzi), `sources.py` (Wikipedia,
arXiv, OpenStax, i tuoi file), `domains.py` (le fonti di ogni disciplina), `update.py` (aggiornamento settimanale e
segnale di riaddestramento).

**L'addestramento (`training/`, `experts/problems*.py`, `catalog.py`, `verify.py`)**
- Generatori di problemi con risposta verificabile per ogni disciplina; per l'informatica la verità sono test
  eseguiti nella sandbox.
- `verify.py`: confronta risposte numeriche con unità (il "premio").
- `catalog.py`: per ogni disciplina generatore, strumenti e premio; gli script accettano `--domain`.
- `prepare_cpt.py`/`train_cpt.py` (pre-addestramento continuato), `make_sft.py` (esempi svolti), `train_grpo.py`
  (rinforzo: premia solo le risposte giuste), `bench_mech.py` (banco di prova su vLLM).
- `sft.py` e `scripts/export_sft.py`: dalle tracce reali ai dataset, anonimizzati.

Dettagli e comandi in `docs/ESPERTI_INGEGNERI.md`.

**Il router locale (`router_model.py`, `scripts/train_router.py`)**: impara da `data/router_seed.jsonl`, dagli
esempi delle skill e dal registro delle decisioni; si attiva con `ROUTER_LOCAL`.

---

## 14. Il corpo in 3D e gli ologrammi

`body/`:
- `assess.py`: `Measures` → `assess()`: grasso % (formula della Marina USA, media con la bilancia se c'è, la foto
  solo come controllo), massa magra e grassa, FFMI, fabbisogno (Mifflin-St Jeor × attività), piano per obiettivo con
  **limiti fissi** (minorenni e sottopeso solo mantenimento, ritmo massimo 0,75 % del peso a settimana, calorie
  minime 1500/1200).
- `avatar.py`: manichino parametrico (anelli ellittici raccordati) dalle circonferenze; versione obiettivo; GLB e
  tavola di confronto.
- `capture.py`: **ricostruzione dal video a 360°**: sagome (U²-Net con onnxruntime o GrabCut), chiusura del giro e
  verso di rotazione, *visual hull* su voxel, marching cubes, colori dai fotogrammi, corpo dell'obiettivo
  deformato fascia per fascia.
- `scan.py`: il flusso completo (`run_scan`, `real_avatar_files`), riduzione delle foto senza EXIF, analisi della
  foto con il modello vision (prompt tecnico e neutro).
- `store.py`: `BodyStore`; `tools.py`: `body_scans`; `gpu.py`: client del worker GPU.

`gpu_worker/`: servizio FastAPI separato da lanciare su una GPU a noleggio (`BODY_GPU_URL`); se non risponde, la
ricostruzione resta sulla CPU del server. Può chiamare un metodo neurale esterno (`RECON_CMD`).

Gli ologrammi li disegna l'app (`holo3d.html` con three.js, `holo2d.html` per i disegni); il server fornisce i GLB
e i dati dell'HUD. Guida completa: `docs/OLOGRAMMA.md`.

---

## 15. Lavori in background

| Lavoro | Dove | Quando |
|---|---|---|
| Briefing del mattino e della sera | `briefing.py` (`BriefingScheduler`) | agli orari scelti dall'utente |
| Suggerimenti proattivi | `proactive.py` (`ProactiveEngine`) | periodicamente, solo se utili |
| Abitudini di posta | `mail_habits.py` | ogni 15 minuti, solo le differenze, nessun modello |
| Promemoria dei documenti | `documents.py` (`DocumentReminders`) | ogni giorno |
| Resoconti mensili | `monthly.py` (`MonthlyScheduler`) | inizio mese |
| Sorveglianza del server | `devops.py` | continua, con avvisi |
| Ricerche approfondite | `research.py` (`ResearchRunner`) | su richiesta, limite al giorno |
| Missioni di scoperta | `discovery/runner.py` | su richiesta, una per utente |
| Corpus degli esperti | `scripts/corpus_update.py` (servizio `corpus` nel compose) | settimanale |

I risultati arrivano come notifica push, messaggio in chat e voce nello storico.

---

## 16. Contatore dei consumi

`usage.py`: un callback di LangChain (`METER`) attaccato a ogni client dei modelli registra per giorno, utente,
agente (preso dal nome dell'agente LangGraph), fornitore e modello: chiamate, token, secondi, costo stimato.
- Groq: token × listino (`PRICES`, sovrascrivibile con `USAGE_PRICES`).
- Endpoint nostro: secondi di GPU × `LOCAL_LLM_GPU_HOURLY`, più l'attesa fatturata dopo ogni raffica
  (`LOCAL_LLM_IDLE_S`).
- `report(days, user)` → totali, proiezione al mese, per agente, per modello, per giorno, per persona. Lo leggono
  l'app (`usage.request`), `GET /usage` e il tool `ai_costs`.

---

## 16a. Studio: ripasso, esercizi e PDF

Spiegazione completa in **`docs/STUDIO.md`**: lezioni per tappa, quiz ed esercizi aperti con le stesse scatole di Leitner delle schede, modalità ripasso (oggi, tutto, errori, esame con voto) con rapporto e tappe deboli, dispensa del corso e scheda di esercizi in PDF (`study_pdf.py`, `GET /files/study/{id}.pdf`).

## 16b. Autonomia: autorizzazioni, regole, revisione notturna

Spiegazione completa in **`docs/AUTONOMIA.md`**. In breve:
- `autonomy.py` — autorizzazioni permanenti con limiti (`autonomy_rules`) e registro di tutte le azioni con
  annulla (`autonomy_log`). Si aggancia a `assistant_tools._propose`, ora `async`: se un'autorizzazione copre
  l'azione la esegue subito, altrimenti mostra la card come prima. Cancellare, pagare, prenotare: mai.
- `triggers.py` — regole «quando… allora…» su email nuove, orari, dispensa, problemi del server; azione
  `notify` o `ask` (turno in background con `Turn.from_trigger`, le azioni chiedono conferma).
- `review.py` — ogni notte rilegge 👎, correzioni, errori, tool falliti e "fatto" non veri; aggiunge esempi al
  router, propone lezioni da approvare (entrano nel contesto con `lessons_for`), collauda il router.

## 17. Configurazione

Tutto da variabili d'ambiente (`config.py`, `Settings`; elenco commentato in `.env.example`). I gruppi principali:

| Gruppo | Variabili |
|---|---|
| Modelli | `GROQ_API_KEY`, `GROQ_MODEL`, `GROQ_FAST_MODEL`, `GROQ_TOOL_FALLBACK_MODEL`, `GROQ_TEMPERATURE`, `GROQ_MAX_TOKENS`, `EXPERT_TIMEOUT` |
| Modelli nostri | `EXPERT_MODELS`, `LOCAL_LLM_URL`, `LOCAL_LLM_KEY`, `LOCAL_LLM_TIMEOUT`, `LOCAL_LLM_THINKING` |
| Dati | `ALFRED_DB`, `CHECKPOINT_DB`, `QDRANT_URL`, `QDRANT_API_KEY`, `QDRANT_COLLECTION`, `MEMORY_TOP_K`, `PROJECTS_DIR`, `CORPUS_DIR` |
| Utenti | `ALFRED_USERS` (hash dei token = famiglia/membro), `ALFRED_TZ` |
| Conversazione | `HISTORY_KEPT`, `HISTORY_FOR_AGENTS`, `TRACES` |
| Router | `ROUTER_LOCAL`, `ROUTER_MODEL_PATH`, `ROUTER_LOCAL_THRESHOLD` |
| Servizi | chiavi di Google, Places, Ticketmaster, Tavily, Spoonacular, USDA, FCM, GitHub… |
| Scoperta e ricerca | `DISCOVERY_*`, `RESEARCH_MAX_PER_DAY` |
| Corpo 3D | `BODY_GPU_URL`, `BODY_GPU_TOKEN`, `BODY_GPU_TIMEOUT`, `BODY_SEG_MODEL` |
| Consumi | `USAGE_METER`, `USAGE_PRICES`, `LOCAL_LLM_GPU_HOURLY`, `LOCAL_LLM_IDLE_S` |

---

## 18. Test

```bash
python -m pytest -q                 # tutta la suite (~1 minuto)
python -m pytest -q tests/test_cad.py -k progetto
```

- `tests/test_backend.py` contiene i finti (`FakeBrain`, `FakeMemory`, `FakeAnalyzer`, servizi del concierge) e
  gli aiuti `connect()`/`send()` per provare il server vero via WebSocket con `TestClient`.
- Un file per area (`test_projects.py`, `test_body.py`, `test_discovery.py`, `test_engineers.py`, `test_usage.py`…).
- I test non chiamano Groq né servizi esterni: i modelli finti e `httpx.MockTransport` simulano le risposte.
- `scripts/eval_router.py` e `scripts/router_cases.py` provano lo smistamento con il modello vero (costa token).
- `scripts/collaudo.py`: collaudo sul server con i servizi veri (Groq, Qdrant, sandbox, server via WebSocket);
  guida in `docs/COLLAUDO.md`. L'app si compila con GitHub Actions (`.github/workflows/android.yml`).

---

## 19. Deploy

- `Dockerfile`: Python, librerie di sistema per OpenCascade e il render, font, modello di segmentazione
  (`/opt/models/u2net_human_seg.onnx`), `requirements.txt`.
- `docker-compose.yml`: servizi `alfred` (il server, `build: .`), `qdrant`, `corpus` (aggiornamento settimanale);
  rete interna `alfred` e rete `web-network` verso Caddy (HTTPS su `alfred-ai-be.duckdns.org`).
- Aggiornare: `cd /opt/alfred_ai && docker compose up -d --build alfred`.
- Log: `docker compose logs -f alfred`.

---

## 20. Come aggiungere…

**Un nuovo agente**
1. `skills/<nome>/SKILL.md` con `name`, `label`, `domain`, una `description` precisa (la legge il router).
2. I suoi tool in un modulo (con `configure()` se servono servizi) e la voce in `build_tools()`.
3. Esempi in `skills/alfred/SKILL.md` (regole di smistamento) e in `data/router_seed.jsonl`.
4. Casi in `scripts/router_cases.py` e un test.

**Un nuovo tool**: funzione `@tool` con uno schema pydantic chiaro (descrizioni dei campi), legge l'utente con
`_turn()`, segna gli effetti sul `Turn`; se l'azione non si annulla, passa da `_propose()`.

**Un nuovo messaggio dell'app**: costante in `protocol.py` e `Protocol.kt`, ramo in `AlfredService.handle()`,
handler `on_…`, test via WebSocket.

**Un nuovo problema di scoperta**: un modulo in `discovery/problems/` con `describe`, `initial`, `evaluate`
(il verificatore) e, se serve, `artifacts`; registrarlo in `problems/__init__.py`.

**Una nuova disciplina di ingegneria**: fonti in `experts/domains.py`, skill, strumenti, generatore di problemi e
voce in `catalog.py` (dettagli in `docs/ESPERTI_INGEGNERI.md`, sezione 10).
