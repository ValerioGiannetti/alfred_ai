# Il backend di Alfred, passo passo

Questa guida segue il codice **nell'ordine in cui viene eseguito**. Prima l'avvio del server, poi la connessione
dell'app, poi un messaggio dalla domanda alla risposta, infine i lavori in background. Per ogni passo dice:
- quale funzione gira e in quale file;
- a cosa serve;
- chi la chiama.

Per l'elenco dei moduli per argomento c'è [`alfred-backend/docs/CODICE_BACKEND.md`](../alfred-backend/docs/CODICE_BACKEND.md).

Come leggere le frecce:

- `A → B` vuol dire «A chiama B»;
- `file.py · Classe.metodo` indica dove sta il codice: tutti i file sono in `alfred-backend/`, quelli senza
  cartella in `alfred-backend/alfred_agents/`.

---

## Indice

1. [L'avvio: da Docker a `build_services`](#1-lavvio-da-docker-a-build_services)
2. [Gli oggetti creati all'avvio, uno per uno](#2-gli-oggetti-creati-allavvio-uno-per-uno)
3. [L'app si collega: `/ws/agent`](#3-lapp-si-collega-wsagent)
4. [Lo smistamento dei messaggi: `handle_raw`](#4-lo-smistamento-dei-messaggi-handle_raw)
5. [Un messaggio di chat dall'inizio alla fine](#5-un-messaggio-di-chat-dallinizio-alla-fine)
6. [Esempio completo: «quali container si sono fermati?»](#6-esempio-completo-quali-container-si-sono-fermati)
7. [Le azioni con conferma (e le autorizzazioni)](#7-le-azioni-con-conferma-e-le-autorizzazioni)
8. [Gli esperti ingaggiati in background](#8-gli-esperti-ingaggiati-in-background)
9. [I lavori in background (senza che tu scriva)](#9-i-lavori-in-background-senza-che-tu-scriva)
10. [Gli endpoint HTTP](#10-gli-endpoint-http)
11. [Lo spegnimento](#11-lo-spegnimento)
12. [Come aggiungere qualcosa](#12-come-aggiungere-qualcosa)

---

## 1. L'avvio: da Docker a `build_services`

```
Dockerfile (CMD)
  └─ uvicorn rest_new:app            ← importa il modulo rest_new.py e prende la variabile `app`
       └─ app = create_app()          ← in fondo a rest_new.py
            └─ FastAPI(lifespan=lifespan)
                 └─ lifespan()        ← uvicorn lo esegue UNA volta, prima di accettare connessioni
                      └─ build_services()   ← crea tutto (sezione 2) e restituisce (auth, svc)
                           app.state.auth   = Authenticator
                           app.state.alfred = AlfredService
```

**Passo per passo**

1. **`Dockerfile`.** Il comando finale è `uvicorn rest_new:app --workers 1`. Il processo è **uno solo** perché
   connessioni aperte, code dei messaggi e lucchetti per utente stanno in memoria.
2. **`rest_new.py`, prime righe.**
   - `load_dotenv()` legge `.env`, così chiavi e impostazioni diventano variabili d'ambiente.
   - Poi gli import e `logging.basicConfig(...)`, che decide il formato dei log che vedi con
     `docker compose logs`.
3. **`create_app(services=build_services)`.**
   - Crea l'oggetto `FastAPI` e registra gli endpoint: quelli HTTP (sezione 10) e il WebSocket `/ws/agent`
     (sezione 3).
   - Il parametro `services` esiste per i test, che passano un `build_services` finto senza rete.
4. **`lifespan(app)`.**
   - Apre `build_services()` con `async with`.
   - Mette i due oggetti principali in `app.state`, dove gli endpoint li ritrovano.
   - Resta in attesa (`yield`) finché il server gira. Alla chiusura cancella i turni ancora in corso
     (`svc.tasks`).
5. **`build_services()`.**
   - È un `@asynccontextmanager` con un `AsyncExitStack`: ogni risorsa aperta registra la sua chiusura con
     `stack.push_async_callback(...)`. Così allo spegnimento tutto si chiude in ordine inverso (sezione 11).

---

## 2. Gli oggetti creati all'avvio, uno per uno

Tutto succede dentro `rest_new.py · build_services()`, **in quest'ordine**. La colonna «Chi lo usa» dice dove
ritroverai l'oggetto più avanti.

### 2.1 Fondamenta

| # | Riga di codice | Classe (file) | A cosa serve | Chi lo usa |
|---|---|---|---|---|
| 1 | `settings = Settings()` | `config.py · Settings` | legge **tutte** le variabili d'ambiente (modelli, percorsi, interruttori) | quasi tutti |
| 2 | `auth = Authenticator(settings.users, …)` | `auth.py · Authenticator` | confronta `sha256(token)` con `ALFRED_USERS` → `User(family_id, member_id)` | `ws_agent`, endpoint HTTP |
| 3 | `store = await Store(settings.db_path).open()` | `store.py · Store` | database SQLite **fonte di verità**: profilo, piani, eventi, dispositivi, impostazioni | tutti i servizi (`store.db`) |
| 4 | `saver = AsyncSqliteSaver…` | LangGraph | salva la **cronologia della chat** per utente (`thread_id = user.id`) | `build_graph` |
| 5 | `memory = await make_memory(settings)` | `memory.py · Memory` / `NullMemory` | ricordi semantici su Qdrant (ricerca ibrida); senza Qdrant usa una memoria vuota | `_context` (recall), `_learn` (remember) |
| 6 | `registry = SkillRegistry(settings.skills_dir)` | `skills.py · SkillRegistry` | legge ogni `skills/<nome>/SKILL.md`: ogni cartella è un **esperto** (prompt, etichetta, dominio). `alfred/` è l'orchestratore | `GroqBrain`, `graph`, router |

### 2.2 Servizi esterni e dati di casa

| # | Oggetto | Classe (file) | A cosa serve |
|---|---|---|---|
| 7 | `concierge` | `make_concierge()` → `alfred_concierge/` | ricerca locali e prenotazioni |
| 8 | `food` | `make_food()` → `alfred_food · FoodAnalyzer` | analisi delle foto dei piatti (solo con `VISION_ENABLED`) |
| 9 | `recipes` | `recipes.py · SpoonacularClient` | ricette, se c'è `SPOONACULAR_API_KEY` |
| 10 | `google_auth`, `google` | `alfred_google · GoogleAuth, GoogleService` | OAuth e client di Calendar, Gmail, Drive |
| 11 | `actions` | `actions.py · ActionManager` | **proposte da confermare** (sezione 7) |
| 12 | `weather` | `weather.py · Weather` | meteo |
| 13 | `household` | `household.py · Household` | spesa, dispensa, scadenze (condivise in famiglia) |
| 14 | `finance` | `finance.py · FinanceClient` | finanze in sola lettura |
| 15 | `trips`, `flights`, `trains` | `trips.py`, `transport.py` | viaggi, voli, stato dei treni |
| 16 | `products` | `products.py · Products` | codici a barre |
| 17 | `study` | `study.py · Study` | percorsi di studio e schede di ripasso |
| 18 | `projects` | `projects.py · Projects` (+ `ProjectFiles`) | progetti dell'Officina e relativi file |
| 19 | `traces` | `traces.py · TraceStore` | tracce delle risposte (👍/👎, revisione notturna); si esportano per l'addestramento con `scripts/export_sft.py`, che lascia fuori per default pratiche, email e salute ([ADDESTRAMENTO_RUNPOD.md](../alfred-backend/docs/ADDESTRAMENTO_RUNPOD.md)) |
| 20 | `health` | `health.py · HealthData` | riepiloghi di Health Connect (solo con l'interruttore acceso) |
| 21 | `contacts` | `contacts.py · Contacts` | rubrica: un contatto per volta, compleanni |
| 22 | `cookbook` | `cookbook.py · Cookbook` | ricettario di famiglia |
| 23 | `documents` | `documents.py · Documents` | documenti personali (**mai** ai modelli) |
| 24 | `devops` | `devops.py · DevOps` (+ `SecretsAudit`) | sorveglianza di server, container e GitHub |
| 25 | `habits` | `mail_habits.py · MailHabits` | ogni 15 min legge le novità di Gmail, senza modelli |
| 26 | `briefing` | `briefing.py · BriefingBuilder` | raccoglie i dati del briefing da tutti i servizi sopra |
| 27 | `fcm` | `fcm.py · FcmSender` | notifiche push Firebase |
| 28 | `expert_library` | `experts/library.py · ExpertLibrary` | biblioteca degli ingegneri (stessa Qdrant della memoria) |

Ognuno ha un `await x.setup()` che crea le sue tabelle se mancano.

### 2.3 Il cervello

| # | Riga | Cosa fa |
|---|---|---|
| 29 | `tools = build_tools(registry, concierge, …)` | **`tools.py · build_tools`**. Prima passa i servizi ai moduli dei tool (`at.configure(google=…)`, `dv.configure(devops)`, `pj.configure(projects)`…), perché i tool sono funzioni senza argomenti di servizio e trovano il servizio in una variabile del modulo. Poi restituisce un dizionario **esperto → lista di tool**, per esempio `"devops": DEVOPS_TOOLS + …` |
| 30 | `brain = GroqBrain(settings, registry, tools)` | **`brain.py · GroqBrain.__init__`**. Crea i client Groq: `self.worker` (modello grande, per gli esperti) e `self.fast` (modello veloce, per lo smistamento). Per ogni esperto crea un agente LangChain con `create_agent(worker, tools, system_prompt=skill.prompt)`. Prepara anche `self.router` (output strutturato `Route`) e `self.learner`. **Riserva** (`fallback.py`): se nel `.env` c'è `FALLBACK_LLM_*`, crea il client di riserva (Cerebras) e lo aggancia a ogni agente con `FallbackMiddleware`. Le chiamate dirette passano da `worker_call`/`fast_call`, router e estrattori da `guarded(...)`. Un interruttore unico (`BREAKER`) manda tutto sulla riserva per 5 minuti dopo 3 errori di servizio di Groq in 2 minuti ([MODELLO_DI_RISERVA.md](MODELLO_DI_RISERVA.md)) |
| 31 | `brain.route_log`, `brain.local_router` | `router_model.py`: registro delle decisioni e router locale facoltativo |
| 32 | `brain.semantic = SemanticRouter(…)` | `semantic_router.py`: ultima rete del router, per somiglianza di significato con `data/router_seed.jsonl` |
| 32b | `drive_docs = DriveDocs(store.db, google, client=memory.client, embedder=…, llm=brain.worker, …)` | `drive_docs.py`: documenti su Google Drive (Biblioteca personale e «Da analizzare»). `setup()` crea la tabella `drive_docs` e la collection Qdrant `user_library`; `configure(...)` lo passa ai tool; `start()` avvia il ciclo (sezione 9). Si crea qui perché usa `brain.worker` per gli appunti dei documenti lunghi ([DOCUMENTI_DRIVE.md](DOCUMENTI_DRIVE.md)) |
| 33 | `graph = build_graph(brain, registry, …, checkpointer=saver)` | **`graph.py · build_graph`**: il grafo route → expert/alfred → finish (sezione 5) |

### 2.4 La sessione e i suoi collegamenti

| # | Riga | Cosa fa |
|---|---|---|
| 34 | `svc = AlfredService(settings, store, memory, registry, brain, graph, …)` | **`service.py · AlfredService`**: il centro di tutto. Contiene `self.hub` (connessioni aperte), `self.user_locks` (un turno alla volta per utente), `self.seen` (messaggi già elaborati), `self.overview` (quadro della giornata) |
| 35 | `contacts.hub = svc.hub`, `svc.drive_docs = drive_docs` | la rubrica deve poter scrivere al telefono; la sessione legge la Biblioteca appena l'utente ricollega Google (`on_google_connected`) |
| 35b | `svc.device_control = DeviceControl(svc.hub, store, fcm, google)` + `start()` | `device_control.py`: comandi al telefono (sveglie, timer, «Non disturbare») via WebSocket o Firebase, e il ciclo del silenzioso negli impegni ([SVEGLIE_E_SILENZIOSO.md](SVEGLIE_E_SILENZIOSO.md)) |
| 35b1 | `svc.photo = PhotoReader()`, `drive_docs.photo = svc.photo` | `photo.py`: foto in chat descritte dal modello di visione e PDF scansionati letti pagina per pagina ([FOTO_IN_CHAT.md](FOTO_IN_CHAT.md)) |
| 35b3 | `svc.week_planner = WeekPlanner(svc)` + `start()` | `week_planner.py`: la domenica sera la proposta della settimana (allenamenti negli spazi liberi, pasti, spesa), approvazione con un tocco ([PIANO_SETTIMANA.md](PIANO_SETTIMANA.md)) |
| 35b4 | `svc.subscriptions = Subscriptions(store.db, store, google, finance, extractor=brain.structured(...))` + `start()` | `subscriptions.py`: abbonamenti e bollette da ricevute email (solo se accese) e app di finanza; avvisi prima dei rinnovi ([ABBONAMENTI.md](ABBONAMENTI.md)) |
| 35b5 | `svc.app_notifications = AppNotifications(store.db, svc, extractor=brain.structured(MessageIntent))` | `app_notifications.py`: notifiche delle altre app già riconosciute dal telefono. Pacchi (stato, regola `package.update`), spese (importo ed esercente), messaggi con un impegno → card evento o sveglia. Il testo dei messaggi non si salva ([NOTIFICHE_APP.md](NOTIFICHE_APP.md)) |
| 35b2 | `svc.food_corrections = FoodCorrections(store.db)` | `alfred_food/corrections.py`: correzioni al riconoscimento del cibo, passate alle foto successive |
| 35c | `svc.places = Places(store.db, svc)`, `svc.overview.places = svc.places` | `places.py`: luoghi dell'utente, arrivi e partenze dal telefono, regole `place.enter`/`place.exit` e avvisi già pronti; il quadro sa dove sei ([LUOGHI.md](LUOGHI.md)) |
| 35d | `svc.leave_by = LeaveBy(svc)` + `start()` | `leave_by.py`: «esci adesso». Prossimo impegno con un luogo → tempo di viaggio (Google Routes con traffico se c'è `GOOGLE_MAPS_API_KEY` o, in mancanza, `GOOGLE_PLACES_API_KEY`; altrimenti OSRM) → avvisi «tra poco», «esci adesso» con Naviga, «sei in ritardo»; evento delle regole `leave.time`; tool `traffico` per «c'è traffico verso casa?» ([ESCI_ADESSO.md](ESCI_ADESSO.md)) |
| 36 | `delegate_mod.configure(svc.delegate, …)` | il tool `ingaggia_esperto` chiamerà `svc.delegate` (sezione 8) |
| 37 | `research_mod.configure(ResearchRunner(…))` | ricerche approfondite in background |
| 37b | `svc.business_plans = BusinessPlans(store.db)` + `setup()` + `bplans_mod.configure(…)` | `business_plans.py`: piani di business salvati dal tool `salva_piano_business`, con le tabelle calcolate da `conti_startup` dello stesso turno; versioni per progetto ([PIANI_BUSINESS.md](PIANI_BUSINESS.md)) |
| 38 | `usage_mod.METER.setup(store.db)` | contatore di token e costi |
| 39 | `cad_tools.configure_progress(svc.cad_progress)` | avanzamento dell'ologramma «in costruzione» |
| 40 | `svc.bodyscans`, `body_tools.configure(…)` | scansione del corpo |
| 41 | `disc_runner.configure(DiscoveryRunner(…))` | missioni di scoperta dell'Officina |
| 42 | `devops.notify = _alarm` + `devops.start()` | allarmi del server agli admin (push + chat) |
| 42b | `security = Security(store.db)`, `admins`/`docker` presi da DevOps, `notify = _security_alarm`, `security.start()` | `security.py`: eventi della Sentinella sull'host, allarmi con «Sono io / Non sono io», battito, container nuovi; riga nel briefing; tool `sicurezza_*` a DevOps ([SENTINELLA.md](SENTINELLA.md)) |
| 43 | `svc.autonomy = Autonomy(store.db)` | autorizzazioni permanenti, registro, annulla |
| 44 | `Cleanup(…)` + `cleaner.start()` | pulizia dei file del server |
| 45 | `svc.backup = Backup(…)` + `start()` | backup notturno cifrato, copia su Drive |
| 46 | `svc.voice_models = VoiceModels(…)` + `_spawn(ensure())` | modelli Vosk scaricati una volta per l'app |
| 47 | `svc.tts = GoogleTTS.from_env(…)` | voce di Alfred generata sul server |
| 48 | `svc.goals`, `svc.goal_runner.start()` | obiettivi lunghi a passi |
| 48a | `svc.leads = Leads(LeadStore(store.db), PlacesSearch(http), http)`, `notify = _lead_notify`, `on_change = svc.push_leads`, `.start()` | `leads.py`: clienti potenziali (ricerca su Google Places, analisi dei siti, punteggio, sezione Clienti, richiami; in chat ogni lead con ☎ telefono e sito, `line`); tool `trova_lead`, `lead_*` all'esperto Business ([CLIENTI_LEAD.md](CLIENTI_LEAD.md)) |
| 48a2 | `svc.income = IncomeStore(store.db)`, `income_mod.configure(svc.income, svc.push_income)`, `briefing.income` | `side_income.py`: seconda entrata (profilo, idee valutate e messe in classifica dal codice, incassi, giudizio); tool `entrata_*` a Business ([SECONDA_ENTRATA.md](SECONDA_ENTRATA.md)) |
| 48b | `svc.threads = ThreadStore(store.db)`, `svc.thread_tracker = ThreadTracker(…, brain.structured(ThreadNote).ainvoke, on_change=svc.push_threads)`, `.start()` | `threads.py`: fili aperti delle conversazioni (card «Riprendi», contesto, briefing); tool `fili_aperti`, `segna_qui`, `chiudi_filo` ad Alfred ([RIPRENDI_DA_DOVE_ERI.md](RIPRENDI_DA_DOVE_ERI.md)) |
| 49 | `svc.triggers` + `habits.on_new = _on_new_mail` | regole «quando… allora…»; una mail nuova fa partire avviso, regole, obiettivi e il controllo delle risposte dei lead |
| 49b | `svc.routine = RoutineMiner(store.db, svc)` + `start()` | `routine_miner.py`: annota i comandi al telefono e i messaggi brevi che chiedi tu (con il luogo, se appena arrivato/uscito); di notte cerca le ripetizioni e propone una regola con la card ([ABITUDINI.md](ABITUDINI.md)) |
| 50 | `svc.review` | revisione notturna degli errori (se le tracce sono attive) |
| 51 | `DocumentReminders`, `MonthlyScheduler`, `BriefingScheduler` | scadenze dei documenti, resoconto mensile, briefing |
| 52 | `_plan_moves_loop` | ogni 30 min rimette a posto gli allenamenti spostati «solo per questa settimana» |
| 53 | `svc.app_updates.watch(svc.announce_app_update)` | APK nuovo pubblicato dalla CI → annuncio alle app |
| 54 | `svc.proactive = ProactiveEngine(svc)` | suggerimenti spontanei |
| 55 | `yield auth, svc` | **il server è pronto** |

---

## 3. L'app si collega: `/ws/agent`

```
App Android/desktop ──wss──► rest_new.py · ws_agent(websocket)
   1. auth.authenticate(header "Authorization: Bearer <token>")   → User o None
   2. websocket.accept()
   3. User None → close(code=4401)                                 (l'app smette di ritentare)
   4. conn = Connection(websocket.send_text, user, deviceId)
   5. svc.hub.add(conn)          → consegna la coda dei messaggi rimasti indietro
   6. svc.on_connect(conn)       → manda lo stato di Google; al telefono anche il piano del silenzioso negli impegni
                                    → _spawn(restore_cards(conn)): rimanda le card ancora da decidere e ricrea
                                      quelle delle lezioni «proposte» perse con un riavvio (sezione 7)
   7. while True: svc.handle_raw(conn, testo ricevuto)             (sezione 4)
   8. alla disconnessione: svc.hub.remove(conn)
```

- **`auth.py · Authenticator.authenticate`.** Toglie `Bearer `, calcola `sha256(token)` e lo confronta a tempo
  costante (`hmac.compare_digest`) con gli hash di `ALFRED_USERS`. Se trova l'hash restituisce `User`, con
  `user.id = "famiglia_membro"`.
- **`service.py · Connection`.** Avvolge il WebSocket. `send(env)` serializza in JSON e spedisce sotto un lucchetto,
  così due task non mescolano due frame. Se l'invio fallisce, segna `open = False` e restituisce `False`.
- **`service.py · Hub`.** Contiene `conns` (le connessioni aperte di ogni utente) e `pending` (una coda di al massimo
  50 messaggi per chi non è collegato).
  - `add` svuota la coda verso la connessione nuova.
  - `reply(conn, env)` prova prima la connessione che ha chiesto, poi un'altra dello stesso utente, poi mette in
    coda.
  - `broadcast(uid, env)` manda a tutti i dispositivi dell'utente.
  - `broadcast_family` manda a tutta la famiglia (spesa, dispensa).

---

## 4. Lo smistamento dei messaggi: `handle_raw`

Ogni frame dell'app è un JSON `{"type": "...", "id": "...", "ts": ..., "payload": {...}}`. I tipi sono costanti in
**`protocol.py`** (`P.CHAT_MESSAGE = "chat.message"`…).

**`service.py · AlfredService.handle_raw(conn, raw)`**:

1. `json.loads`. Se il JSON non è valido risponde `P.error("Messaggio non valido")`.
2. Scrive nel log `[IN] user=… type=…`.
3. Un grande `if/elif` sul `type` sceglie il metodo `on_…`.
   - **I lavori lunghi** (chat, foto, azioni, Google…) partono con `self._spawn(...)`: un task separato, così il
     ciclo di lettura del WebSocket non si blocca e i `ping` continuano a ricevere risposta.
   - **I lavori brevi** (lista della spesa, dispensa…) sono `await` diretti.

Le voci principali:

| `type` in arrivo | Metodo chiamato | Cosa fa |
|---|---|---|
| `ping` | — | risponde `pong` |
| `chat.message` | `_spawn(on_chat)` | **un turno di chat** (sezione 5) |
| `action.confirm` / `action.cancel` | `_spawn(on_action)` | esegue o annulla una proposta (sezione 7) |
| `plan.request` / `plan.confirm` | `on_plan_request` / `on_plan_confirm` | programmi di nutrizione e allenamento |
| `shopping.*`, `pantry.*` | `on_shopping`, `on_pantry` | spesa e dispensa (poi `broadcast_family`) |
| `study.*`, `projects.*`, `documents.*`, `trip.*` | `on_study`, `on_projects`, … | schermate dell'app |
| `goals.*`, `autonomy.*` | `on_goals`, `on_autonomy` | obiettivi, autorizzazioni, regole |
| `income.request` | `handle` → `income.app_data` | card «Seconda entrata» nella sezione Business (`push_income` dopo ogni modifica) |
| `leads.*` | `on_leads` | sezione Clienti: elenco, cambio di stato, «non contattare», elimina (`push_leads` aggiorna tutti i dispositivi) |
| `threads.*` | `on_threads` | card «Riprendi»: elenco dei fili aperti, «Fatto» / «Non mi interessa» (`push_threads` aggiorna tutti i dispositivi) |
| `research.*`, `business.*` | `on_research`, `on_business` | ricerche approfondite; piani di business (elenco, piano completo, elimina, «Salva su Drive» con `business_to_drive`) |
| `health.sync`, `contacts.*` | `on_health`, `on_contacts` | dati dal telefono |
| `device.result`, `device.settings`, `place.event`, `app.notification` | `on_device` (→ `Places.event` per i luoghi, → `AppNotifications.handle` per le notifiche delle altre app) | esito di un comando al telefono (sveglia, timer, «Non disturbare»), impostazioni del telefono |
| `device.register` | `store.register_device` | token FCM per le push |
| `chat.history` | `on_chat_history` | cronologia all'apertura dell'app |
| `food.analyze`, `food.correction`, `bodyscan.*` | `on_food`, `on_bodyscan` | foto del cibo (con la correzione dell'utente e le correzioni passate, [CORREZIONI_CIBO.md](CORREZIONI_CIBO.md)) e scansione del corpo |
| tipo sconosciuto | — | `P.error("Tipo di messaggio non supportato")` |

---

## 5. Un messaggio di chat dall'inizio alla fine

```mermaid
sequenceDiagram
    participant App
    participant S as service.py (AlfredService)
    participant G as graph.py
    participant B as brain.py (GroqBrain)
    participant T as tool (es. devops.py)
    App->>S: chat.message {text}
    S-->>App: chat.ack, chat.typing
    S->>S: _run_turn → _context (data, profilo, ricordi, quadro)
    S->>G: graph.astream(messaggi + ctx)
    G->>B: route() → quali esperti?
    B-->>G: Route [devops]
    G->>B: run_expert("devops", task)
    B->>T: l'agente chiama i tool (server_status…)
    T-->>B: risultato in testo
    B-->>G: ExpertResult(message)
    G->>G: finish → salva in cronologia
    G-->>S: results
    S-->>App: chat.reply (+ card, proposte, liste aggiornate)
    S->>S: keep_promise, _learn (in background)
```

### 5.1 `service.py · on_chat(conn, env)`

Chiamato da `handle_raw` per `chat.message`.

1. Manda subito `chat.ack {id}`, così l'app sa che il messaggio è arrivato e smette di ritentare.
2. Se `id` è già in `self.seen[user]`, si ferma: è un doppione, rimandato dall'app dopo una riconnessione.
3. `async with self.user_locks[user.id]`: **un turno alla volta per utente**. Un secondo messaggio aspetta che
   finisca il primo.
4. Manda `chat.typing {typing: true, agent: "Alfred"}`.
4b. Se il messaggio ha una **foto** (`image`), `photo.py · PhotoReader.describe` la fa descrivere al modello di
   visione e `attach_description` aggiunge la descrizione al testo. Da qui in poi è un messaggio normale.
4c. Solo testo, niente foto: `_spawn(routine.record_chat(...))` annota il messaggio se è breve e ripetibile
   (abitudini, `routine_miner.py`).
5. `traces.mark_correction(...)`: se il testo è un «no, intendevo…», la risposta precedente viene segnata come
   sbagliata.
6. **`_run_turn(...)`**: il lavoro vero (5.2) → `results, turn`.
7. `_save_traces(...)`: salva le tracce **prima** di consegnare, così un 👍 dato subito trova la traccia.
8. **`_deliver(...)`**: manda tutto all'app (5.8).
9. **`keep_promise(...)`**: rete di sicurezza (5.9).
10. Se qualcosa esplode, risponde «Scusami, qualcosa non ha funzionato».
11. Sempre: `chat.typing {typing: false}`.
12. Fuori dal lucchetto: `_spawn(self._learn(...))` impara dal turno (5.10).
13. `thread_tracker.add(user, text, results)`: il turno entra tra quelli in sospeso. Se gli esperti sono diversi
    dal turno prima (cambio d'argomento), i turni precedenti diventano la nota di un filo aperto, scritta dal
    modello veloce (`threads.py`).

### 5.2 `service.py · _run_turn(conn, text, msg_id, voice)`

Chiamato da `on_chat`, e anche dalle regole, dall'iniziativa e dai passi degli obiettivi.

1. `store.profile(user.id)`: il profilo (peso, allergie, città…).
2. **`_context(...)`**: costruisce il testo di contesto (5.3).
3. Crea un **`Turn`** (`tools.py · Turn`) e lo mette in `current_turn` (un `ContextVar`).
   - È il «quaderno» del turno: chi è l'utente, fuso orario, posizione.
   - È anche il posto dove i tool **appoggiano** gli effetti: `turn.proposals`, `turn.cards`,
     `turn.shopping_changed`…
   - I tool non mandano mai niente all'app da soli: lo fa `_deliver` alla fine.
4. Prepara `inputs = {"messages": [HumanMessage(text)], "ctx": ctx, "domain_ctx": …, "results": RESET}` e
   `config = {"thread_id": user.id}`. Il `thread_id` fa sì che LangGraph carichi **la cronologia di
   quell'utente** dal `saver`.
5. `async for update in self.graph.astream(...)`: esegue il grafo un nodo alla volta.
   - Quando il nodo `route` ha deciso, manda `chat.typing` con il nome dell'esperto («DevOps sta scrivendo…»).
   - Quando finiscono `expert` o `alfred`, raccoglie i loro `results`.
6. `current_turn.reset(token)`.

### 5.3 `service.py · _context(user_id, profile, text, voice)`

Chiamato da `_run_turn` e `_run_delegated`. Restituisce `(ctx, domain_ctx)`, cioè il testo che ogni modello riceve
insieme alla domanda:

- `## Oggi`: data e ora nel fuso dell'utente;
- se il messaggio è vocale, l'istruzione «rispondi breve, adatto alla voce»;
- `## Profilo`: da `store.profile_text`;
- `## Come rivolgerti`: «signore»…, da `skills.address_line`;
- la posizione dal telefono, se c'è;
- `## Abitudini`: da `store.habits_summary`;
- `## Ricordi pertinenti`: da **`memory.recall(user_id, text)`**, la ricerca su Qdrant;
- `## Programmi`: stato dei piani di nutrizione e allenamento. Il piano completo va in `domain_ctx`, cioè solo
  all'esperto di quel dominio;
- `## Quadro della giornata`: da **`overview.py · DayOverview.get`** (agenda, meteo, dispensa, compleanni…);
- `## Fili aperti`: i 3 discorsi lasciati a metà più recenti (`threads.context_text`), così «riprendiamo…»
  funziona con qualsiasi esperto;
- lo stato dell'account Google.

### 5.4 Il grafo: `graph.py · build_graph`

```
START → route ─┬─ (nessun esperto) ──────→ alfred ─┐
               └─ (Send × N, in parallelo) → expert ┴→ finish → END
```

| Nodo | Funzione | Cosa fa | Chiama |
|---|---|---|---|
| `route` | `route(state)` | decide **quali esperti** servono | `brain.route(...)` (5.5) |
| (arco) | `fan_out(state)` | nessun esperto → `"alfred"`; altrimenti un `Send("expert", …)` **per esperto**, eseguiti in parallelo | — |
| `expert` | `expert(payload)` | fa lavorare un esperto | `run_assignment(...)` → `brain.run_expert(...)` (5.6) |
| `alfred` | `alfred(state)` | Alfred risponde da solo (saluti, cultura generale) | `brain.chat(...)` |
| `finish` | `finish(state)` | ordina le risposte come le ha decise il router, le aggiunge alla cronologia con **lo stesso id** del messaggio che andrà all'app, taglia la cronologia a `history_kept` | — |

Il grafo **pensa e basta**: non tocca database né WebSocket. Gli effetti li applica la sessione in `_deliver`.

**`graph.py · run_assignment(brain, registry, a, messages, ctx, domain_ctx, timeout)`** è chiamato dal nodo
`expert` e anche da `service._run_delegated` (sezione 8).
- Aggiunge il contesto del dominio e le lezioni approvate della revisione notturna
  (`review.lessons_for`).
- Chiama `brain.run_expert` con un **tempo massimo** (`expert_timeout`).
- Non solleva mai eccezioni: un errore o il tempo scaduto diventano un messaggio per te.

### 5.5 Lo smistamento: `brain.py · GroqBrain.route(history, ctx)`

Chiamato dal nodo `route`. Usa più reti una dopo l'altra:

1. **`needs_no_expert(text)`.** Saluti e ringraziamenti brevi («ciao», «grazie mille») → nessun esperto, senza
   chiamare il modello.
2. **`_route_inner`.**
   - Se c'è il **router locale** (`router_model.py · LocalRouter.predict`), attivo e sicuro, decide lui.
   - Altrimenti decide **`_route_llm`**. Gli esperti oggi sono 20, uno per cartella in `skills/`: tra gli ultimi
     arrivati c'è `business`. Il modello veloce riceve il prompt di Alfred, il catalogo degli
     esperti (`registry.catalog()`, costruito dalle `description` degli `SKILL.md`) e gli ultimi 8 messaggi, e
     restituisce un `Route` con al massimo 3 `Assignment(expert, task)`.
   - Se la risposta è vuota per una richiesta vera, chiede un **secondo parere**.
   - `_valid` scarta i nomi inesistenti e i doppioni.
   - Ogni decisione va nel registro (`_log_route`), che serve ad addestrare il router.
3. **Le guardie** sono correzioni con regole scritte, senza modello:
   - `project_guard`: Officina;
   - `training_guard`: allenamento;
   - **`routing_cues.domain_guard`**: la **tabella di parole chiave** per ogni dominio, per esempio «container»
     → devops, «whatsapp» → comunicazioni. Se il router non ha scelto nessuno ma le parole indicano un dominio,
     lo corregge.
4. **`semantic.match(text)`** (`semantic_router.py`) è l'ultima rete. Se ancora nessuno è scelto, confronta il
   significato della frase con le frasi di esempio. Non si usa quando il messaggio risponde a una domanda di
   Alfred, perché lì conta la cronologia.

### 5.6 L'esperto al lavoro: `brain.py · GroqBrain.run_expert(name, task, history, ctx)`

Chiamato da `run_assignment`.

1. **Prepara i messaggi.** `render_history(...)` prende gli ultimi messaggi; `with_turn_context(...)` aggiunge il
   contesto e l'incarico del router.
2. **`_run_with_fallback(...)`** sceglie il modello.
   - Se l'esperto ha un modello nostro (`EXPERT_MODELS`, vLLM), prova quello.
   - Altrimenti, o se quello fallisce, usa l'agente Groq.
3. **`_invoke_agent(...)` → `agent.ainvoke({"messages": msgs})`** esegue l'agente LangChain.
   - Il modello legge il prompt dell'esperto (`SKILL.md` più il carattere comune `_carattere.md`).
   - **Decide da solo quali tool chiamare.** LangChain esegue il tool, rimanda il risultato al modello e ripete
     finché il modello scrive la risposta finale.
   - Se il modello scrive una chiamata a un tool malformata (`tool_use_failed`), riprova a temperatura bassa e
     poi sul modello di riserva.
4. **La risposta.**
   - Per tutti gli esperti tranne nutrizione e allenamento, la risposta è l'ultimo messaggio dell'agente.
   - Per **nutrizione e allenamento** c'è una seconda fase. `StructuredFormatter.expert_out` trasforma la
     risposta in un `ExpertOut` strutturato (il programma) e `check_plan` lo controlla, con una correzione se
     serve.
5. Restituisce un `ExpertResult(name, label, message, plan_action, out, trace)`.

### 5.7 Un tool: com'è fatto

I tool sono funzioni con `@tool` (LangChain) e uno schema Pydantic degli argomenti. La **docstring** è la
descrizione che il modello legge per decidere quando usarli. Per esempio, in `devops.py`:

```python
@tool(args_schema=WatchInput)
async def container_watch(container: str, watch: bool) -> str:
    """Smette o riprende a controllare un container…"""     ← il modello legge questo
    if (err := _check()): return err                        ← sei un admin? DevOps è configurato?
    … _devops.docker.find(name) …                           ← usa il servizio passato da dv.configure(devops)
    return "…testo per il modello…"
```

- **Da dove vengono i servizi.** `_devops` è la variabile del modulo riempita all'avvio da
  `build_tools → dv.configure(devops)`.
- **Chi sta parlando.** `tools.py · _turn()` legge il `Turn` del turno in corso.
- **Gli effetti per l'app.** Il tool li mette nel `Turn`, per esempio `t.proposals.append(...)`, e **non li manda
  da sé**.

Alcuni tool agiscono sul **telefono**, per esempio `device_control.py · imposta_sveglia`:
1. preparano il comando (`alarm.set`, ora, giorni);
2. `DeviceControl.send` lo manda sul WebSocket e aspetta `device.result`, oppure lo manda con Firebase se l'app è
   chiusa;
3. il tool dice «fatto» solo con la conferma del telefono.

Se il turno nasce da una regola o da un obiettivo, il comando passa prima dalla card di conferma.

Alcuni tool chiamano a loro volta un modello, quando il lavoro è troppo grande per un solo passaggio. Per esempio
`drive_docs.py · analizza_documento`:
1. trova il file su Drive (`DriveDocs.find`);
2. lo legge per intero (`DriveDocs.read` → `drive.download` → `attachments.extract_text`);
3. se è lungo, `DriveDocs.analyze` lo divide in sezioni e fa scrivere degli appunti per ciascuna a `brain.worker`;
4. restituisce testo o appunti all'esperto (Pratiche), che scrive l'analisi.

### 5.8 La consegna: `service.py · _deliver(conn, results, turn, msg_id)`

Chiamato da `on_chat`, e anche da `_run_delegated` e dai passi degli obiettivi.

1. **I programmi.** Se un esperto ha creato o aggiornato un programma (`plan_action`), `_apply_plan` lo salva in
   `store` e prepara il messaggio per l'app.
2. **Il testo.** Per ogni risposta:
   - **`honest_reply(text, turn)`** corregge le frasi tipo «fatto!» quando in realtà serve ancora la tua
     conferma, e lo segnala alla revisione;
   - se il messaggio era vocale, `payload["speak"] = voice.spoken_text(...)` è la versione breve da leggere ad
     alta voce;
   - poi `hub.reply(conn, chat.reply {...})`.
3. **Le card.** Locali del concierge (`turn.cards`), ricette (`turn.recipe_cards`), PDF dello Studio
   (`turn.study_pdf`) e piano di business appena salvato (`turn.business_plan` → `business.card` in chat e
   `business.list` aggiornata).
4. **Le liste cambiate.** Quando il `Turn` le segnala (spesa, dispensa, viaggi, studio, progetti), le versioni
   aggiornate vanno a tutti i telefoni dell'utente o della famiglia.
5. **Le azioni.** `turn.auto_actions` diventano card «fatto da solo» con Annulla; `turn.proposals` diventano card
   **da confermare** (sezione 7).
6. **Il quadro della giornata.** `overview.invalidate(...)` lo azzera quando qualcosa è cambiato.

### 5.9 `service.py · keep_promise(uid, user_text, results, turn)`

Chiamato da `on_chat` dopo `_deliver`. Copre il caso in cui Alfred abbia risposto «DevOps sta controllando, tra
poco arriva la risposta» **senza** ingaggiare nessuno.
1. Cerca la promessa con la regex `_PROMISE`.
2. Capisce quale esperto serve: prima dalle parole della domanda (`routing_cues.matches`), poi dal significato,
   infine dal nome citato nella risposta.
3. Lo ingaggia davvero con `self.delegate(...)` (sezione 8).

### 5.10 `service.py · _learn(user_id, text, reply)`

Avviato con `_spawn` da `on_chat`, dopo la risposta, quindi non la rallenta.

1. **`brain.learn(...)`.** Il modello veloce estrae un oggetto `Learned` con tre parti:
   - `profile`: dati detti chiaramente («peso 80 kg»);
   - `memories`: preferenze ed eventi;
   - `forget`: cose da dimenticare.
2. **Il profilo.** `store.update_profile(...)` lo aggiorna. Il peso entra anche nello storico.
3. **La memoria.** `memory.remember(...)` aggiunge i ricordi su Qdrant e `memory.forget(...)` toglie quelli da
   dimenticare.

---

## 6. Esempio completo: «quali container si sono fermati?»

Questo è il percorso esatto nel codice:

1. **L'app manda il messaggio.** Arriva `{"type": "chat.message", "payload": {"text": "Quali container si sono
   fermati?"}}`.
2. **`ws_agent`** riceve il testo e chiama `svc.handle_raw(conn, raw)`.
3. **`handle_raw`** vede `chat.message` e chiama `self._spawn(self.on_chat(conn, env))`.
4. **`on_chat`** manda `chat.ack`, prende il lucchetto, manda «Alfred sta scrivendo…» e chiama `_run_turn`.
5. **`_run_turn`** chiama `_context` (data, profilo, ricordi, quadro), crea il `Turn` e chiama
   `graph.astream(...)`.
6. **Il nodo `route`** chiama `brain.route`, che a sua volta chiama `_route_llm`:
   - il modello veloce sceglie `devops`;
   - se non lo sceglie, ci pensa `domain_guard`, perché «container» è nella tabella di devops.
7. **L'app vede il nome dell'esperto.** `_run_turn` riceve l'aggiornamento di `route` e manda «DevOps sta
   scrivendo…».
8. **`fan_out`** crea `Send("expert", {devops})` e il nodo `expert` chiama `run_assignment`, che chiama
   `brain.run_expert("devops", …)`.
9. **L'agente DevOps** legge `skills/devops/SKILL.md` e chiama il tool `server_status`.
   - `server_status` sta in `devops.py` e usa `_devops.docker.containers()`, cioè il proxy Docker in sola
     lettura;
   - restituisce lo stato dei container.
10. **L'agente scrive la risposta** con i container fermi e il loro codice di uscita.
11. **Il nodo `finish`** salva domanda e risposta nella cronologia (SQLite, `thread_id = utente`).
12. **`_deliver`** passa la risposta per `honest_reply` e la manda all'app con `hub.reply(chat.reply)`.
13. **Il riavvio, se lo chiedi.** Se rispondi «riavvialo», nel turno successivo DevOps chiama
    `propose_container_restart`. Il tool chiama `_propose` e sulla tua app compare la card «Riavvio il
    container?» (sezione 7).

Se il router avesse sbagliato e Alfred avesse risposto da solo «ho ingaggiato DevOps…», ci sono due reti:
- `ingaggia_esperto` (il tool di Alfred);
- `keep_promise`.

Entrambe portano a `svc.delegate` (sezione 8).

---

## 7. Le azioni con conferma (e le autorizzazioni)

Ogni azione che esce da Alfred segue lo stesso percorso: email, eventi in agenda, prenotazioni, riavvii,
chiamate, messaggi.

```
tool (es. propose_email, proponi_chiamata, propose_container_restart)
  └─ assistant_tools.py · _propose(kind, title, summary, execute, details)
       ├─ autonomy.check(...) → c'è un'autorizzazione permanente che la copre?
       │    sì → execute() subito → autonomy.record(...) → turn.auto_actions   (card «fatto» con Annulla)
       └─ no → actions.propose(...) → PendingAction (scade in 10 min, vale una volta, solo per te)
               turn.proposals.append(action.proposal)
_deliver → l'app mostra la card
L'utente tocca «Conferma» → action.confirm {proposalId, consent: true}
  └─ handle_raw → on_action
       └─ actions.confirm(id, utente, consent)   ← controlla proprietario, scadenza, consenso
            └─ execute()                          ← il codice che fa davvero l'azione
       └─ autonomy.record(...)                    ← nel registro, con l'annulla se c'è
       └─ hub.reply(action.result {status, message, url})
```

- **Il modello non esegue mai niente.** Il codice che agisce è la funzione `execute` definita dentro il tool, e
  `ActionManager` la chiama solo dopo il tuo tocco.
- **Il contenuto di `execute`.** Per una mail chiama Gmail `send`; per un riavvio chiama il proxy Docker; per una
  chiamata restituisce solo `url: "tel:…"`, che l'app apre.
- **Tipi che non si possono autorizzare in modo permanente.** I tipi irreversibili non sono in
  `autonomy.py · KINDS`, quindi `_propose` mostra sempre la card: cancellazioni, prenotazioni, chiamate e
  messaggi…

### Card che non si perdono (`docs/CARD_DA_CONFERMARE.md`)

```
L'app si collega → on_connect → restore_cards(conn)
   ├─ (amministratori) review.lessons("proposed") senza una card aperta con ref "lesson:<id>"
   │     └─ review.propose_lesson(lezione) → _propose(..., ttl 24 h, ref="lesson:<id>")
   └─ actions.open_for(uid)  → ogni card non scaduta e non decisa → conn.send(action.proposal)
L'app le mette in coda: ne mostra una, con «1 di N»; chiusa una, apre la successiva.

Impostazioni › Autonomia › Lezioni → lesson.update {id, action: approve | reject | forget}
   └─ on_autonomy → review.decide(id, approve)  (forget → review.forget)
        └─ actions.drop_ref(uid, "lesson:<id>") → hub.broadcast(action.result "cancelled")
             ← la card della stessa lezione sparisce dagli altri schermi
```

- `PendingAction.ref` dice che cosa decide la card; serve a non ricrearla due volte.
- Le card restano in memoria: dopo un riavvio tornano solo quelle delle lezioni, perché sono nel database.
  Le altre (email, agenda…) scadono comunque in 10 minuti e vanno richieste di nuovo.

---

## 8. Gli esperti ingaggiati in background

Serve quando Alfred risponde da solo ma la domanda era per un esperto, oppure quando un lavoro deve proseguire
dopo la risposta.

```
Alfred (agente) → tool ingaggia_esperto(esperto, compito)        delegate.py
   └─ svc.delegate(uid, expert, task, user_text)                  service.py
        ├─ _spawn(_run_delegated(...))
        └─ _spawn(_learn_route(...))     ← la frase entra negli esempi del router semantico
_run_delegated:
   1. aspetta il lucchetto dell'utente   ← parte dopo la fine del turno di Alfred
   2. «DevOps sta scrivendo…» ai dispositivi collegati
   3. graph.aget_state → cronologia fino all'ultima domanda
   4. _context + Turn
   5. graph.run_assignment(...)          ← lo stesso esperto della sezione 5.6
   6. graph.aupdate_state(..., as_node="finish")   ← la risposta entra in cronologia
   7. _deliver(_BackgroundConn, ...)     ← nessun WebSocket suo: hub.reply prova i dispositivi collegati o mette in coda
   8. nessuna app aperta → svc.push(...) (notifica)
```

Usano lo stesso schema (`_BackgroundConn` + `run_assignment` o `_run_turn`):
- `run_goal_step`, per i passi degli obiettivi;
- `run_trigger`, per le regole «quando… allora…»;
- `run_initiative`, per l'iniziativa autorizzata.

---

## 9. I lavori in background (senza che tu scriva)

Tutti partono in `build_services` con `.start()`. Ognuno è un ciclo `while True: tick(); sleep(intervallo)`
dentro un `asyncio.Task`.

| Ciclo | File · metodo | Ogni | Cosa fa | Come ti raggiunge |
|---|---|---|---|---|
| Briefing | `briefing.py · BriefingScheduler.tick` | 30 s | è l'ora del briefing del mattino o della sera? Allora chiama `svc.deliver_briefing`: `BriefingBuilder.build` raccoglie i dati, `brain.compose("briefing", …)` scrive il testo | `svc.push` + `hub.broadcast(chat.reply)` + cronologia |
| Suggerimenti | `proactive.py · ProactiveEngine.tick` | 5 min | regole senza modello (allenamento saltato, cibi in scadenza, valigia…), il **Consigliere** (`advisor.py`) sui segnali del quadro (senza «Ora di prepararsi» se «esci adesso» è acceso), mail senza risposta; se non scatta niente, la riflessione (`reflection.py`). Al massimo 2 al giorno, mai di notte | `deliver`: push + chat con il pulsante «sì» |
| Sicurezza | `security.py · Security._loop → tick` | 1 min | battito della Sentinella fermo da 10 minuti → allarme «la sentinella tace»; container con immagine mai vista, privilegiati o con il socket di Docker | `notify` = `_security_alarm` (push + chat con «Sono io / Non sono io») |
| Server | `devops.py · DevOps._loop → check` | 5 min | `self_heal` riavvia i container caduti e libera il disco; `problems()` cerca i problemi nuovi o risolti | `notify` = `_alarm` (push + chat agli admin) |
| Posta | `mail_habits.py · MailHabits` | 15 min | novità di Gmail; per ogni mail nuova chiama `on_new` = `_on_new_mail` | `svc.mail_alert` (avviso se importante), `triggers.emit("email.received")`, `goal_runner.on_email`, `leads.on_email` (un lead contattato ha risposto?) |
| Biblioteca su Drive | `drive_docs.py · DriveDocs.tick → sync_user` | 3 h (`DRIVE_DOCS_INTERVAL_H`) | per chi ha dato la lettura di Drive: legge i file nuovi o cambiati in Alfred/Biblioteca, li indicizza (Qdrant `user_library`) e toglie quelli spariti | niente messaggi: poi gli esperti li trovano con `cerca_nei_miei_documenti` |
| Silenzioso negli impegni | `device_control.py · DeviceControl.tick → push_dnd_plan` | 15 min | per chi l'ha acceso: impegni di oggi e domani da Google Calendar → al telefono solo se cambiati | `device.command dnd.plan` (WebSocket o Firebase) |
| Piano della settimana | `week_planner.py · WeekPlanner.tick → deliver` | 5 min | la domenica dalle 18:30, una volta: costruisce la proposta (codice) e la salva in sospeso | push + chat con il pulsante «Approva» (→ `applica_piano_settimana`) |
| Esci adesso | `leave_by.py · LeaveBy.tick → plan → deliver` | 5 min | dalle 6 alle 23: impegni delle prossime 3 ore con un luogo (agenda letta al massimo ogni 15 min); partenza dal luogo in cui sei o dalla posizione del telefono (`location.now`, solo nelle 2 ore prima, max 3 volte); ora di partenza = inizio − viaggio − margine | push + chat con il pulsante «Naviga»; «sei in ritardo» con «Avvisa» (→ il messaggio passa dalla card); regola `leave.time` |
| Abitudini | `routine_miner.py · RoutineMiner.tick → candidates → propose` | 10 min | dalle 3:40, una volta per notte: ultime 4 settimane di `routine.seen` → schemi per ora (±30 min, almeno 3 giorni) o per luogo (entro 20 min da arrivo/uscita) → al massimo una proposta | card «Nuova regola» + push; Annulla = non la ripropone |
| Abbonamenti | `subscriptions.py · Subscriptions.tick` | 1 h | di notte, una volta a settimana, rilegge le ricevute (se accese) e l'app di finanza; tra le 9 e le 20 avvisa dei rinnovi in arrivo | push + chat con il pulsante «Disdici» |
| Regole | `triggers.py · Triggers.tick / emit` | 60 s + eventi | «quando… allora…»: orari, mail, dispensa, problemi del server, arrivi e uscite dai luoghi, «esci adesso», pacchi. Le regole scadute (`fino_al`) non partono; quelle «una volta sola» si chiudono al primo avviso; ogni 6 ore circa `cleanup` cancella quelle finite da 7 giorni | azione ask → `svc.run_trigger` (turno in background); azione notify → `svc.notify_rule`: push, chat con «Non serve più» e **cronologia** con «[Avviso della regola n° N]» ([REGOLE_CHE_SCADONO.md](REGOLE_CHE_SCADONO.md)) |
| Clienti | `leads.py · Leads.tick` | 1 ora | contattati da 7 giorni senza risposta → un solo richiamo proposto; promemoria con data arrivata; via i lead mai contattati dopo 30 giorni | `notify` = `_lead_notify` (push + chat con pulsante) |
| Fili aperti | `threads.py · ThreadTracker.tick` | 2 min | turni in sospeso fermi da 30 minuti → nota del filo; fili aperti non toccati da 30 giorni → scaduti | `svc.push_threads` → card «Riprendi» |
| Obiettivi | `goals.py · GoalRunner.tick` | 5 min | passi degli obiettivi da eseguire; un passo con `repeat_days` (ricerca periodica) si riprogramma da solo (`next_repeat`) fino alla scadenza o al passo dopo, con i risultati precedenti in `history` | `svc.run_goal_step` → chat + notifica; «Niente di nuovo» di un passo ripetuto resta solo nel diario ([OBIETTIVI_E_WEB.md](OBIETTIVI_E_WEB.md)) |
| Backup | `backup.py · Backup` | 03:30 | backup cifrato, copia su Drive, prova di ripristino la domenica | registro dell'autonomia, avvisi agli admin |
| Pulizia | `cleanup.py · Cleanup` | periodico | doppioni, file vecchi o orfani, cestino | avvisi agli admin |
| Revisione | `review.py · Review` | 03:00 | analizza gli errori del giorno: esempi al router, lezioni da approvare | `review_deliver` / `review_propose` |
| Documenti | `documents.py · DocumentReminders` | periodico | scadenze dei documenti | `svc.document_reminder` |
| Mensile | `monthly.py · MonthlyScheduler` | 1 volta al mese | resoconto del mese | `svc.deliver_report` |
| App Android | `app_updates.py · AppUpdates.watch` | quando cambia il file | la CI pubblica un APK nuovo | `svc.announce_app_update` → `app.update` + push dati |

**Fuori dal processo di Alfred c'è il container `alfred_corpus`** (`scripts/corpus_update.py --loop`).
- Aggiorna una volta a settimana, di notte, la biblioteca degli ingegneri.
- Ogni giro gira in un processo figlio, con il calcolo dei vettori a blocchi piccoli e un tetto di memoria del
  container, così non può togliere RAM ad Alfred e Qdrant ([CORPUS_MEMORIA.md](CORPUS_MEMORIA.md)).

**Come arriva una notifica: `service.py · push(uid, title, body)`.**
1. `store.devices(uid)` dà i token FCM registrati.
2. `fcm.send(...)` manda la notifica a ciascun telefono.
3. Un token scaduto viene cancellato.

Restituisce `True` se almeno un telefono l'ha ricevuta.

---

## 10. Gli endpoint HTTP

Sono in `create_app`. Tutti, tranne `/health` e `/oauth/...`, chiedono `Authorization: Bearer <token>`.

| Endpoint | A cosa serve |
|---|---|
| `GET /health` | controllo di salute di Docker (`HEALTHCHECK`) |
| `GET /oauth/google/callback` | ritorno dal consenso Google → `google_auth` salva i token → `svc.on_google_connected` (stato alle app + prima lettura della Biblioteca su Drive) |
| `POST /voice/transcribe` | audio → testo (`voice.py`, Whisper di Groq) |
| `GET /voice/tts/info`, `POST /voice/tts` | voce di Alfred generata sul server (`tts.py`) |
| `GET /voice/models`, `GET /voice/models/<nome>.zip` | modelli Vosk per l'app (`voice_models.py`) |
| `GET /app/android/latest.json`, `/app/android/alfred.apk` | aggiornamento automatico dell'app |
| `GET /files/cad/…`, `/files/pcb/…`, `/files/study/…`, `/files/body/…` | file generati: modelli 3D, schede PCB, PDF di studio, scansioni |
| `GET /files/business/<id>.pdf` | PDF di un piano di business, generato al volo da `business_pdf.py` (solo del proprietario) |
| `GET /usage` | consumi AI |
| `POST /security/events` | la **Sentinella** sull'host (`sentinel/sentinella.py`) manda eventi e battito con il token `SENTINEL_TOKEN` (a parte da quello degli utenti) → `security.handle_events` → `Security.ingest`. Senza token configurato risponde 404 |
| `POST /device/event` | il telefono con l'app chiusa manda l'esito di un comando, le impostazioni un arrivo/uscita da un luogo (`place.event`) o una notifica di un'altra app già riconosciuta (`app.notification`) → `svc.on_device` |
| `WS /ws/agent` | la chat e tutto il resto (sezione 3) |

---

## 11. Lo spegnimento

`docker compose up -d` (con l'immagine nuova) o `restart` mandano SIGTERM a uvicorn. Poi:

1. `lifespan` riprende dopo lo `yield` e cancella i turni in corso (`svc.tasks`).
2. Si chiude l'`async with build_services()`: l'`AsyncExitStack` esegue **in ordine inverso** tutte le
   `push_async_callback` registrate.
   - Ferma i cicli: proactive, briefing, mensile, regole, obiettivi, fili aperti (scrive prima le note dei
     discorsi in sospeso, massimo 20 secondi ciascuno), backup, pulizia, DevOps.
   - Chiude i client HTTP: Google, meteo, voli, TTS.
   - Per ultimo chiude il database (`store.close`).

---

## 12. Come aggiungere qualcosa

**Un esperto nuovo**
1. Crea `alfred-backend/skills/<nome>/SKILL.md`, con nel frontmatter `name`, `label` e una `description` chiara:
   il router la legge.
2. Dagli i suoi tool in `tools.py · build_tools`, aggiungendo `"<nome>": [...]` al dizionario.
3. Aggiungi le parole chiave in `routing_cues.py · CUES` e qualche frase di esempio in
   `data/router_seed.jsonl`.
4. Aggiungilo agli **esempi per esperto** in `skills/alfred/SKILL.md` (un test controlla che ci siano tutti) e
   ai casi di `scripts/router_cases.py`.
5. Se fa conti, mettili in un tool scritto in codice: il modello non li stima a mente. Un esempio è
   `business.py · conti_startup` ([ESPERTO_BUSINESS.md](ESPERTO_BUSINESS.md)).

**Un tool nuovo**
1. Scrivi una funzione `@tool` con uno schema Pydantic e una docstring chiara.
2. Leggi l'utente da `_turn()`.
3. Se l'azione esce da Alfred, passa da `_propose`.
4. Mettila nella lista dell'esperto in `build_tools`.

**Un tipo di messaggio nuovo con l'app**
1. Aggiungi la costante in `protocol.py`.
2. Aggiungi il ramo in `handle_raw` e un metodo `on_…` in `AlfredService`.
3. Fai lo stesso in `Protocol.kt` dell'app.

**Un servizio nuovo** (dati, client esterno)
1. Crealo in `build_services`, con `await x.setup()` e `stack.push_async_callback(x.aclose)` se ha risorse da
   chiudere.
2. Passalo a `AlfredService(...)` o ai tool con `configure(...)`.

**Test:** in `alfred-backend/tests/`; si lanciano con `python -m pytest -q`.
