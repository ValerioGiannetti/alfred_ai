# Alfred e i suoi modelli: guida passo passo al codice

Questa guida spiega tutto il codice che serve a far diventare Alfred un maggiordomo con **modelli suoi**: il router
locale, le tracce delle risposte, i giudizi 👍/👎, l'esportazione dei dataset, il banco di prova e il collegamento
degli esperti ai modelli addestrati. Alla fine ci sono gli esempi per addestrare e servire gli adattatori LoRA.

Indice

1. [Il quadro generale](#1-il-quadro-generale)
2. [Mappa dei file](#2-mappa-dei-file)
3. [Il router locale: `router_model.py`](#3-il-router-locale-router_modelpy)
4. [Addestrare il router: `scripts/train_router.py`](#4-addestrare-il-router-scriptstrain_routerpy)
5. [Il router dentro Alfred: `brain.py → route()`](#5-il-router-dentro-alfred-brainpy--route)
6. [Le tracce: `traces.py`](#6-le-tracce-tracespy)
7. [Da dove nascono le tracce: `brain.py`, `graph.py`, `service.py`](#7-da-dove-nascono-le-tracce)
8. [I giudizi dall'app: 👍/👎 e "cosa non andava"](#8-i-giudizi-dallapp)
9. [Dalle tracce ai dataset: `sft.py` e `scripts/export_sft.py`](#9-dalle-tracce-ai-dataset)
10. [Il banco di prova: `scripts/eval_experts.py`](#10-il-banco-di-prova)
11. [Esperti su modelli nostri: `EXPERT_MODELS` e la riserva Groq](#11-esperti-su-modelli-nostri)
12. [Addestrare un adattatore (esempio con Unsloth)](#12-addestrare-un-adattatore)
13. [Servire gli adattatori con vLLM](#13-servire-gli-adattatori-con-vllm)
14. [Il ciclo mensile, comando per comando](#14-il-ciclo-mensile)
15. [Privacy: cosa entra e cosa no](#15-privacy)
16. [Test](#16-test)
17. [Domande frequenti](#17-domande-frequenti)

---

## 1. Il quadro generale

```
 messaggio
    │
    ▼
 ┌──────────────────┐   sicuro?  sì ──► esperto/i scelti dal router locale (nessuna chiamata a Groq)
 │  router locale   │──────────────┐
 │ (CPU, ~ms)       │   no         ▼
 └──────────────────┘          router Groq (come prima)
    │ registra la decisione in router_log
    ▼
 ┌──────────────────────────────────────────────────────────────┐
 │ esperto: agente con prompt + tool                             │
 │   EXPERT_MODELS lo assegna a un adattatore?                   │
 │     sì → vLLM (modello base + LoRA dell'esperto)              │
 │           └─ errore / spento / timeout → Groq                 │
 │     no → Groq                                                 │
 └──────────────────────────────────────────────────────────────┘
    │ traccia: prompt, conversazione vista, tool, risposta, modello usato
    ▼
 risposta all'app ──► 👍 / 👎 (+ commento)  ·  "no, intendevo…" = correzione implicita
    │
    ▼
 export_sft.py ──► data/sft/<esperto>/{train,test}.jsonl  (anonimizzati)
    │
    ▼
 addestramento LoRA (Unsloth, GPU) ──► eval_experts.py ──► SUPERATO? ──► EXPERT_MODELS
```

Tre principi guidano tutto il codice:

- **Niente si rompe se manca un pezzo.** Niente modello del router? Decide Groq. Server di casa spento? Risponde
  Groq. Tracce spente? Alfred funziona uguale.
- **Niente entra in produzione senza superare una prova.** Il router ha la sua soglia "pronto", gli esperti il
  banco di prova. I casi di prova non finiscono mai nell'addestramento.
- **Dati personali fuori dai dataset.** Anonimizzazione all'esportazione, documenti personali mai, esperto
  "pratiche" escluso per default.

---

## 2. Mappa dei file

| File | Cosa fa |
|---|---|
| `alfred_agents/router_model.py` | modello del router: caratteristiche del testo, regressione logistica, decisione, registro delle decisioni |
| `alfred_agents/data/router_seed.jsonl` | 173 frasi di partenza scritte a mano, per il router |
| `scripts/train_router.py` | addestra e misura il router, salva `router_model.npz` |
| `scripts/router_cases.py` | casi di prova del router: tenuti fuori dall'addestramento, servono a misurarlo (§4) |
| `alfred_agents/traces.py` | tabelle `traces` e `trace_prompts`, giudizi, correzioni implicite |
| `alfred_agents/sft.py` | anonimizzazione, conversione nel formato chat, divisione train/test, regole del giudice |
| `scripts/export_sft.py` | esporta i dataset per esperto |
| `scripts/eval_experts.py` | banco di prova di un candidato contro le risposte di riferimento |
| `alfred_agents/brain.py` | router (locale + Groq), esperti con modello locale e riserva Groq, tracce |
| `alfred_agents/graph.py` | nodo `alfred`: aggancia la traccia della risposta diretta |
| `alfred_agents/service.py` | salva le tracce dopo il turno, riceve i giudizi, segna le correzioni |
| `alfred_agents/config.py` | `EXPERT_MODELS`, `LOCAL_LLM_*`, `TRACES`, `ROUTER_LOCAL*` |
| App: `ui/screens/ChatScreen.kt` | 👍/👎 sotto le risposte, finestra "Cosa non andava?" |
| App: `data/AlfredRepository.kt` | `rateMessage()`: invia `chat.feedback` |

---

## 3. Il router locale: `router_model.py`

Il router decide **chi** risponde. È un problema di classificazione: dato un testo, una o più etichette tra gli
esperti (`agenda`, `cuoco`, …) oppure `alfred` (nessun esperto). Non serve un LLM: basta un classificatore.

### 3.1 Dal testo ai numeri: `normalize()` e `ngram_features()`

```python
def normalize(text):   # "Perché è GIÙ?!" → "perche e giu"
```
Minuscole, accenti tolti (`unicodedata.normalize("NFKD")` separa la lettera dall'accento, poi si scartano i segni
"combining"), punteggiatura via.

```python
def ngram_features(texts, dim=2**14):
```
Per ogni frase:
1. prende le **parole intere** (`w:agenda`) e i **pezzi di 3, 4 e 5 lettere** di ogni parola con gli spazi ai bordi
   (`" ag"`, `"age"`, `"gen"`, …, `"nda "`);
2. ogni pezzo diventa un numero di colonna con **hashing**: `zlib.crc32(pezzo) % 16384`. Niente vocabolario da
   salvare: una parola mai vista finisce comunque in qualche colonna;
3. conta le occorrenze, applica `log1p` (una parola ripetuta 5 volte non deve pesare 5 volte) e normalizza il
   vettore a lunghezza 1 (norma L2).

Perché i pezzi di parola: "agneda" condivide con "agenda" molti trigrammi, quindi i due vettori si somigliano
(il test `test_ngrammi_robusti_ai_refusi_e_agli_accenti` lo verifica: similarità > 0,6). Lo stesso vale per le
parole flesse: "prenoto", "prenotare", "prenotazione".

### 3.2 Il significato: `features()`

```python
async def features(texts, embed, use_embed):
    x = ngram_features(texts)
    if use_embed:
        e = _l2(np.asarray(await embed(texts)))
        x = np.hstack([x, e])
```
Se sul server c'è FastEmbed (lo stesso modello multilingue della memoria), al vettore degli n-grammi si attacca
l'**embedding** della frase: 768 numeri che rappresentano il significato ("ho fame" e "cosa mangio" sono vicini
anche senza parole in comune). Il modello salvato ricorda se è stato addestrato con o senza embedding
(`use_embed`) e con quale modello (`embed_model`): se in produzione non coincide, il router locale si spegne da
solo invece di sbagliare.

### 3.3 Il modello: `train_logreg()`

Regressione logistica **uno-contro-tutti**, scritta in numpy:
- una colonna di pesi per etichetta: `w` ha forma `(caratteristiche, etichette)`, `b` un bias per etichetta;
- probabilità = `sigmoid(x @ w + b)`: ogni etichetta ha la **sua** probabilità indipendente, quindi una frase
  può accendere due esperti (multi-etichetta);
- perdita: entropia incrociata binaria per etichetta, con **peso per esempio** (`weights`: il seme vale 1,0, le
  decisioni registrate di Groq 0,7) e **bilanciamento**: le etichette con pochi esempi hanno i positivi pesati
  `sqrt(negativi/positivi)`, così "officina" con 12 esempi non viene schiacciata da "alfred" con 30;
- ottimizzatore **Adam** a batch completo (300–500 passi, `lr=0.1`), con regolarizzazione L2 (`l2=1e-5`).

Il gradiente, riga per riga:
```python
p = sigmoid(x @ w + b)                       # previsione
g = (p - y) * peso_esempio * peso_classe      # errore pesato
gw = x.T @ g / n + l2 * w                     # gradiente dei pesi
gb = g.mean(0)                                # gradiente dei bias
# Adam: medie mobili del gradiente (m) e del suo quadrato (v), con correzione del bias iniziale
```

### 3.4 Dalla probabilità alla decisione: `decide()`

```python
def decide(labels, p, threshold, none_threshold, text=""):
```
1. **esperti** = etichette con probabilità ≥ 0,5 (escluso `alfred`);
2. nessun esperto → se la migliore è `alfred` e supera `none_threshold` (0,9) → "risponde Alfred", sicuro;
   altrimenti incerto;
3. **più esperti** → mai sicuro: le richieste doppie le decide Groq, che sa scrivere un incarico separato per
   ciascuno;
4. un esperto → sicuro solo se `prob ≥ threshold` (0,85, `ROUTER_LOCAL_THRESHOLD`) **e** stacca la seconda
   etichetta di almeno 0,3 (margine);
5. infine la regola `COMBO`: frasi tipo "prenota il ristorante **e mettilo** in agenda" o "dieta **e**
   allenamento" → incerto ("forse due richieste").

### 3.5 Salvataggio: `RouterModel`

`save()` scrive un `.npz` compresso con `w`, `b` e un JSON di metadati (`labels`, `use_embed`, `embed_model`,
numero di esempi, data, risultati delle prove, **`ready`**). `load()` lo rilegge. È un file di pochi MB, accanto
al database (`ROUTER_MODEL_PATH`).

### 3.6 In produzione: `LocalRouter`

```python
LocalRouter(path, mode="shadow", embed=..., embed_model=..., threshold=0.85)
```
- `mode`: `off` (spento), `shadow` (prevede ma decide Groq), `on` (decide lui quando è sicuro);
- `reload()`: a ogni previsione controlla la data del file; se `train_router.py` ha salvato un modello nuovo lo
  ricarica da solo, senza riavviare Alfred;
- `active`: c'è un modello e la modalità non è off;
- `decides`: modalità `on` **e** modello con `ready=True`. Un modello che non ha passato le prove resta in
  osservazione anche se scrivi `on`;
- `predict(text, after_question)`: calcola le caratteristiche, chiama `decide()`, poi un'ultima regola: se il
  messaggio è una **risposta breve a una domanda di Alfred** ("sì", "il secondo", "va bene") o ha meno di due
  parole, non è sicuro: serve la cronologia, quindi decide Groq. Qualsiasi errore → `None` (decide Groq).

### 3.7 Il registro: `RouterLog`

Tabella `router_log`: per ogni messaggio il testo, gli esperti scelti, **chi** ha deciso (`llm` o `local`), cosa
avrebbe scelto il router locale e con che sicurezza, se era una risposta a una domanda. Si cancella dopo 365
giorni. Serve due volte: come dati di addestramento (Groq fa da insegnante) e per il confronto in modalità shadow.

---

## 4. Addestrare il router: `scripts/train_router.py`

```bash
docker exec alfred_backend python scripts/train_router.py            # addestra, misura, salva
docker exec alfred_backend python scripts/train_router.py --dry-run  # misura senza salvare
docker exec alfred_backend python scripts/train_router.py --report   # confronto shadow
docker exec alfred_backend python scripts/train_router.py --no-embed # solo n-grammi
```

Passo per passo (`main()`):

1. **Dati** (`load_data()`):
   - il seme `router_seed.jsonl`;
   - gli esempi della skill di Alfred (`skill_examples()` legge le righe `  - agenda: "…", "…"` di
     `skills/alfred/SKILL.md`);
   - dal registro, l'**ultima** decisione di Groq per ogni testo (`source == "llm"`), escluse le risposte a una
     domanda;
   - poi pulizia: niente doppioni, niente frasi di una parola, niente testi presenti nei **casi di prova**
     (`router_cases.py`), che devono restare "mai visti".
2. **Embedding**: prova a caricare FastEmbed; se non c'è, solo n-grammi.
3. **Validazione incrociata a 5 parti**: divide i dati in 5, addestra su 4 e misura sulla quinta, 5 volte.
   Stampa accuratezza, **copertura** (quanti messaggi decide da solo) e **precisione quando decide da solo**:
   è il numero che conta per la modalità `on`.
4. **Casi di prova**: addestra su tutto il training e misura sugli 84 casi di `router_cases.py`, stampando gli
   errori commessi quando era sicuro.
5. **Soglie** in cima al file: `MIN_HOLDOUT_PRECISION = 0.95`, `MIN_CV_PRECISION = 0.92`. Se entrambe sono
   superate, `ready = True`.
6. **Salvataggio**: il modello finale si riaddestra **anche** sui casi di prova (più dati), e si salva con i
   risultati e `ready`.

`--report` legge il registro e stampa: accordo totale con Groq, accordo quando il router locale era sicuro, gli
ultimi disaccordi. È così che decidi quando passare a `ROUTER_LOCAL=on`.

---

## 5. Il router dentro Alfred: `brain.py → route()`

```python
async def route(self, history, ctx):
    if needs_no_expert(testo): return Route([])                 # "ciao", "grazie": nessun esperto
    after_question = l'ultima risposta di Alfred finiva con "?"
    if self.local_router.active:
        local = await self.local_router.predict(testo, after_question)
        if local.confident and self.local_router.decides:
            registra("local"); return Route(esperti del router locale, incarico = testo)
    route = await self._route_llm(...)                          # il router Groq di sempre
    registra("llm", con accanto la previsione locale)
    return route
```
In modalità shadow la previsione locale si calcola e si registra, ma decide sempre Groq. Il router e il registro
si collegano all'avvio in `rest_new.py` (`brain.route_log`, `brain.local_router`).

---

## 6. Le tracce: `traces.py`

Una **traccia** è tutto quello che serve per ripetere un turno in addestramento:

| Colonna | Contenuto |
|---|---|
| `id` | lo stesso id del messaggio arrivato all'app (così il 👍 si aggancia alla traccia giusta) |
| `expert` | chi ha risposto (`cuoco`, `alfred`, …) |
| `model` | `qwen/qwen3.8-27b` (Groq) oppure `local:cuoco` (adattatore) |
| `prompt_hash` | il prompt di sistema, salvato una sola volta in `trace_prompts` |
| `user_text` | il messaggio dell'utente |
| `messages` | la conversazione **vista dall'esperto**: cronologia, contesto del turno, chiamate ai tool, risultati, risposta (JSON di `messages_to_dict`) |
| `reply` | il testo finale arrivato all'app |
| `rating`, `comment` | 👍 = 1, 👎 = -1, e il commento |
| `signal`, `correction` | `corrected` + il testo, se l'utente ha corretto subito dopo |

Metodi principali:
- `add(...)`: inserisce la traccia (se `TRACES=off` non fa niente);
- `rate(user, id, rating, comment)`: aggiorna il giudizio, **solo** sulle proprie risposte; `rating=0` lo toglie;
- `mark_correction(user, testo)`: se il testo inizia come una correzione (regex `CORRECTION`: "no,", "non
  intendevo", "hai sbagliato", "ti ho detto", …) segna **le risposte dell'ultimo turno** di quell'utente, purché
  recenti (30 minuti, `CORRECTION_WINDOW_MS`). Le risposte dello stesso turno sono quelle nate entro 60 secondi
  dall'ultima;
- `rows(since, experts)`: legge le tracce con il prompt, per l'esportazione;
- `stats()`: risposte, 👍, 👎 e correzioni per esperto.

E la funzione `quality(row)`:
- `bad`: 👎, corretta o finita in errore → **mai** nei dataset;
- `good`: 👍;
- `ok`: nessun segnale, né buono né cattivo.

---

## 7. Da dove nascono le tracce

### 7.1 `brain.py`

```python
def make_trace(prompt, name, model, messages):
    return {"prompt": prompt, "prompt_name": name, "model": model,
            "messages": messages_to_dict(list(messages))}
```
`create_agent` restituisce in `result["messages"]` tutta la conversazione dell'esperto: l'input (cronologia +
contesto + incarico), ogni `AIMessage` con le sue `tool_calls`, ogni `ToolMessage` con il risultato, la risposta
finale. `make_trace` la serializza così com'è.

In `run_expert()`:
```python
result, model = await self._run_with_fallback(name, self.agents[name], msgs)
res.trace = make_trace(skill.prompt, name, model, result["messages"])
```
In `chat()` (Alfred in prima persona) la traccia va in una `ContextVar`, `CHAT_TRACE`. Perché non un attributo
del cervello: `GroqBrain` è condiviso tra tutti gli utenti e i turni in parallelo, e un attributo verrebbe
sovrascritto da un altro turno. Una `ContextVar` impostata dentro una coroutine resta visibile a chi l'ha
attesa con `await` nello **stesso** task asyncio, e solo lì.

### 7.2 `graph.py`

Il nodo `expert` ha già la traccia in `ExpertResult.trace`. Il nodo `alfred` la prende dalla `ContextVar`:
```python
res = ExpertResult(name="alfred", ..., trace=CHAT_TRACE.get())
```
Entrambi aggiungono l'`id` (uuid) che diventa l'id del messaggio in cronologia e nell'app.

### 7.3 `service.py`

Nel gestore del messaggio di chat, in quest'ordine:
```python
await self.traces.mark_correction(user, text)      # 1. questo messaggio corregge la risposta di prima?
results, turn = await self._run_turn(...)            # 2. il turno (router, esperti)
await self._deliver(conn, results, turn, msg_id)     # 3. risposte all'app
await self._save_traces(user, text, results)         # 4. una traccia per ogni risposta con testo
```
Il salvataggio avviene **dopo** la consegna, così non rallenta la risposta, ed è protetto da `try`: una traccia
persa non ferma mai la conversazione.

---

## 8. I giudizi dall'app

### 8.1 L'app (Android)

- `ChatMessage.rating`: 0, 1 o -1.
- `ChatScreen.kt → MessageBubble`: sotto le risposte **di testo** degli esperti (non le card, non le proposte,
  non i tuoi messaggi) compaiono 👍 e 👎 (`RateIcon`). Il 👍 si accende in arancione, il 👎 in rosso; toccarli di
  nuovo li toglie.
- Dopo un 👎 si apre `WhyDialog`: "Cosa non andava?", con scorciatoie ("Sbagliata", "Non ha capito", "Troppo
  lunga", "Ha inventato") e un campo libero. "Salta" invia il 👎 senza commento.
- `AlfredRepository.rateMessage(id, rating, comment)`: aggiorna subito la bolla e invia
  `chat.feedback {id, rating, comment}`. Senza connessione rimette il valore di prima e avvisa.

### 8.2 Il server

`service.on_feedback()` → `traces.rate()`. Un giudizio su una risposta senza traccia (per esempio un messaggio
proattivo) si registra solo nel log.

Perché i commenti contano: un 👎 con "Ha inventato" ti dice di togliere quella risposta dal dataset **e** di
guardare il prompt o le fonti dell'esperto. Un 👎 con "come avrebbe dovuto rispondere" è un esempio corretto
pronto da aggiungere a mano al dataset.

---

## 9. Dalle tracce ai dataset

### 9.1 `sft.py`

**`Anonymizer(real_names)`**
- i nomi veri (dai profili, più quelli passati con `--names`) diventano nomi finti **stabili**: "Valerio" è sempre
  "Marco" in tutte le conversazioni, così restano coerenti;
- regex per email, IBAN, codice fiscale, cellulari italiani e indirizzi ("via Garibaldi 12" → "via Roma 1"; il
  nome della via deve iniziare con la maiuscola, così "corso di inglese 2" resta com'è);
- `value()` applica lo stesso agli **argomenti dei tool** (dict e liste).

**`to_chat(row, anon)`**: dai messaggi LangChain al formato chat di OpenAI/Hugging Face:

| LangChain | Formato chat |
|---|---|
| prompt della skill | `{"role": "system", ...}` in testa |
| `human` | `{"role": "user", "content": ...}` |
| `ai` con `tool_calls` | `{"role": "assistant", "tool_calls": [{"type": "function", "function": {"name", "arguments": "<json>"}}]}` |
| `tool` | `{"role": "tool", "tool_call_id": ..., "content": ...}` |
| `ai` finale | `{"role": "assistant", "content": ...}` |

È il formato che `tokenizer.apply_chat_template()` dei modelli Qwen, Gemma e Llama capisce direttamente, tool
compresi.

**`is_test(id, pct)`**: `sha1(id) % 100 < pct`. La divisione dipende solo dall'id, quindi un esempio finito nel
test **ci resta per sempre**, anche nelle esportazioni dei mesi successivi. Senza questo, il test di marzo
finirebbe nel train di aprile e la prova diventerebbe truccata.

**`build(rows, anon, min_quality, test_pct, exclude, mix_general)`**:
1. scarta esperti esclusi, tracce `bad`, e (con `--min good`) quelle senza 👍;
2. scarta le conversazioni incomplete (`valid_chat`: serve un utente e una risposta finale testuale);
3. divide train/test per esperto;
4. aggiunge al train di ogni esperto un 20% di risposte di **Alfred in prima persona** (`mix_general`): un
   adattatore addestrato solo sulle ricette dimentica come si risponde a "grazie";
5. mescola con un seme fisso (risultati ripetibili).

### 9.2 `scripts/export_sft.py`

```bash
docker exec alfred_backend python scripts/export_sft.py --stats             # quante tracce per esperto
docker exec alfred_backend python scripts/export_sft.py                     # esporta (qualità ok)
docker exec alfred_backend python scripts/export_sft.py --min good          # solo 👍
docker exec alfred_backend python scripts/export_sft.py --experts cuoco --names "Giulia,Matteo"
docker cp alfred_backend:/data/sft ./sft      # la cartella è accanto al database (ALFRED_DB): adatta il percorso
```
Scrive `sft/<esperto>/train.jsonl`, `sft/<esperto>/test.jsonl` e `sft/stats.json`. Ogni riga:
```json
{"messages": [...], "meta": {"id": "…", "expert": "cuoco", "quality": "ok", "model": "qwen/qwen3.8-27b"}}
```
`meta` non entra nell'addestramento: serve a ritrovare l'esempio e a sapere da quale modello viene.

---

## 10. Il banco di prova

```bash
python scripts/eval_experts.py --expert cuoco --model cuoco --url http://server-casa:8000/v1 --out report.json
```

Due prove su ogni caso di `test.jsonl`. **Nessun tool viene eseguito**: niente eventi creati o email mandate
durante una prova.

**1. Risposta finale.** `split_final()` taglia la conversazione prima della risposta finale: il candidato vede
la cronologia, le chiamate ai tool e i loro risultati, e scrive la risposta. Un **giudice** (il modello Groq di
Alfred, con `JUDGE_PROMPT`: correttezza, utilità, carattere, sicurezza; la lunghezza non è un merito) confronta
candidato e riferimento **due volte**, scambiando A e B. `combine()` mette insieme i due verdetti:
- coerente nei due ordini → vince o perde;
- il giudice preferisce sempre la prima posizione → pari.

È la correzione standard del "position bias" dei giudici LLM.

**2. Prima azione.** `split_first_action()` taglia prima della prima risposta dell'assistente. Il candidato
riceve gli **schemi** dei tool veri dell'esperto (`build_tools()` + `bind_tools()`) e si controlla se chiama lo
stesso tool del riferimento (o nessuno, se il riferimento non ne chiamava).

**Esito** (`Gate`):
- vince o pareggia almeno il **50%** dei casi (cioè è almeno buono quanto Groq);
- sceglie il tool giusto almeno **9 volte su 10**.

Solo allora "SUPERATO: puoi aggiungerlo a EXPERT_MODELS". Il report JSON contiene ogni caso con la risposta del
candidato: leggi le sconfitte, ti dicono cosa manca nei dati.

---

## 11. Esperti su modelli nostri

### 11.1 Configurazione (`config.py`, `.env`)

```ini
LOCAL_LLM_URL=http://server-casa:8000/v1     # vLLM, API compatibile OpenAI
LOCAL_LLM_KEY=locale
LOCAL_LLM_TIMEOUT=45
EXPERT_MODELS=cuoco:cuoco,alfred:carattere   # esperto:adattatore  (oppure JSON)
```
`parse_expert_models()` accetta sia `cuoco:cuoco,istruzione:scienze` sia `{"cuoco": "cuoco"}`; le voci rotte si
ignorano. L'esperto `alfred` indica Alfred in prima persona.

### 11.2 Come funziona (`brain.py`)

All'avvio, per ogni voce di `EXPERT_MODELS`:
```python
self.local_agents[name] = create_agent(self.local_llm(adapter), tools=..., system_prompt=skill.prompt)
```
**Stesso prompt e stessi tool** dell'agente Groq: cambia solo il motore. `local_llm()` crea un `ChatOpenAI` che
punta a vLLM, con `model=adapter` (in vLLM il nome del modello sceglie l'adattatore) e `max_retries=0`: se il
server è giù, meglio passare subito a Groq che riprovare.

A ogni richiesta:
```python
async def _run_with_fallback(self, name, groq_agent, msgs):
    if name in self.local_agents:
        try:
            return await self._invoke_agent(local, msgs, name), "local:<adattatore>"
        except Exception:
            log.warning("modello locale non disponibile, uso Groq")
    return await self._invoke_agent(groq_agent, msgs, name), settings.model
```
`_invoke_agent()` contiene il secondo tentativo per le chiamate ai tool malformate (lo stesso di prima). Il nome
del modello usato finisce nella traccia, così nei dataset sai quali risposte vengono dai tuoi adattatori.

Perché non `ChatOpenAI(...).with_fallbacks([groq])`: `create_agent` vuole un modello di chat su cui fare
`bind_tools()`, e due agenti separati sono più espliciti e più facili da testare.

---

## 12. Addestrare un adattatore

Sulla macchina con la GPU (RunPod o il server di casa). Esempio completo per un esperto, con Unsloth e LoRA in
bf16 (consigliato per Qwen3.5). Verifica il nome esatto del modello sul catalogo Unsloth.

```python
# train_lora.py — uso: python train_lora.py cuoco
import json, sys
from datasets import load_dataset
from unsloth import FastLanguageModel
from unsloth.chat_templates import train_on_responses_only
from trl import SFTTrainer, SFTConfig

EXPERT = sys.argv[1]
BASE = "unsloth/Qwen3.5-9B"

# 1. modello base, in bf16 (niente quantizzazione 4 bit per Qwen3.5)
model, tok = FastLanguageModel.from_pretrained(BASE, max_seq_length=8192,
                                               load_in_4bit=False, load_in_16bit=True)

# 2. adattatore LoRA su tutte le proiezioni di attenzione e MLP
model = FastLanguageModel.get_peft_model(
    model, r=16, lora_alpha=16, lora_dropout=0,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    use_gradient_checkpointing="unsloth")

# 3. dati: il template di chat del modello trasforma "messages" (con i tool) in testo
ds = load_dataset("json", data_files={"train": f"sft/{EXPERT}/train.jsonl",
                                      "test": f"sft/{EXPERT}/test.jsonl"})
def fmt(batch):
    return {"text": [tok.apply_chat_template(m, tokenize=False) for m in batch["messages"]]}
ds = ds.map(fmt, batched=True, remove_columns=["messages", "meta"])

# 4. addestramento
trainer = SFTTrainer(model=model, tokenizer=tok, train_dataset=ds["train"], eval_dataset=ds["test"],
    args=SFTConfig(dataset_text_field="text", per_device_train_batch_size=2, gradient_accumulation_steps=4,
                   num_train_epochs=2, learning_rate=2e-4, warmup_ratio=0.05, lr_scheduler_type="cosine",
                   logging_steps=10, eval_strategy="steps", eval_steps=50, save_strategy="no",
                   bf16=True, output_dir=f"out/{EXPERT}", seed=7))

# 5. si impara SOLO dalle risposte dell'assistente (non a ripetere prompt e contesto)
trainer = train_on_responses_only(trainer, instruction_part="<|im_start|>user\n",
                                  response_part="<|im_start|>assistant\n")
trainer.train()

# 6. si salva solo l'adattatore (decine o centinaia di MB)
model.save_pretrained(f"lora/{EXPERT}")
tok.save_pretrained(f"lora/{EXPERT}")
```

Cosa guardare durante l'addestramento:
- la **loss di test** (`eval_loss`) deve scendere. Se risale mentre quella di train scende, il modello sta
  imparando a memoria: meno epoche, più dati, o `r` più basso;
- quanti esempi: per il formato bastano 500–1.000 buoni, per "come ragiona un esperto" ne servono qualche
  migliaio.

Gli iperparametri che contano:

| Parametro | Valori tipici | Effetto |
|---|---|---|
| `r` | 8–32 | capacità dell'adattatore |
| `lora_alpha` | = r | scala della modifica |
| `learning_rate` | 1e-4 – 2e-4 | troppo alto = rovina il modello base |
| `num_train_epochs` | 1–3 | oltre, tende a imparare a memoria |
| `max_seq_length` | 4096–8192 | deve contenere prompt + contesto + tool |

---

## 13. Servire gli adattatori con vLLM

Sul server di casa (o un server GPU):
```bash
pip install vllm
vllm serve Qwen/Qwen3.5-9B \
  --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3 \
  --enable-lora --max-loras 4 --max-lora-rank 16 \
  --lora-modules cuoco=./lora/cuoco carattere=./lora/alfred istruzione=./lora/istruzione \
  --api-key locale --port 8000
```
- `--enable-auto-tool-choice --tool-call-parser qwen3_coder`: indispensabili, gli esperti usano i tool;
- un solo modello base in memoria, gli adattatori si montano per richiesta: `model="cuoco"` → base + LoRA cuoco;
- `--max-lora-rank` deve essere ≥ il rango usato in addestramento;
- con 24 GB di VRAM e un 9B, se la memoria non basta, usa una versione quantizzata del base (AWQ) con gli stessi
  adattatori, oppure abbassa `--max-model-len`.

Raggiungerlo dal server di Alfred senza aprire porte sul router di casa: una VPN (WireGuard o Tailscale), poi
`LOCAL_LLM_URL=http://<ip-vpn-di-casa>:8000/v1`.

Per gli esperti ingegneri (meccanica e le discipline che seguiranno): [`ESPERTI_INGEGNERI.md`](ESPERTI_INGEGNERI.md).
Il percorso completo per avere la GPU in casa (hardware, Ubuntu, Tailscale, vLLM in Docker, ordine degli
esperti) è in [`PIANO_MODELLI_IN_CASA.md`](PIANO_MODELLI_IN_CASA.md).

---

## 14. Il ciclo mensile

```bash
# 1. sul server di Alfred: stato dei dati
docker exec alfred_backend python scripts/export_sft.py --stats
docker exec alfred_backend python scripts/train_router.py --report

# 2. router: riaddestramento (anche ogni 2–4 settimane)
docker exec alfred_backend python scripts/train_router.py
#    se stampa "Pronto per ROUTER_LOCAL=on" e il --report è buono → ROUTER_LOCAL=on nel .env

# 3. dataset
docker exec alfred_backend python scripts/export_sft.py
docker cp alfred_backend:/data/sft ./sft

# 4. sulla GPU: un adattatore alla volta
python train_lora.py cuoco

# 5. servirlo (anche solo per la prova) e misurarlo
vllm serve ... --lora-modules cuoco=./lora/cuoco
python scripts/eval_experts.py --expert cuoco --model cuoco --url http://server-casa:8000/v1 --out cuoco.json

# 6. SUPERATO → EXPERT_MODELS=cuoco:cuoco nel .env di Alfred, riavvio
#    NON superato → leggi le sconfitte nel report, migliora i dati, riprova il mese dopo
```

Ordine consigliato degli adattatori: cuoco → memoria (`learn`) → "maggiordomo operativo" (agenda, comunicazioni,
spesa, casa, finanze, viaggi, concierge, devops, briefing: si può fare **un solo** adattatore per tutti, esportando
con `--experts agenda,comunicazioni,...` e unendo i file) → carattere di Alfred → istruzione → nutrizionista e
trainer.

---

## 15. Privacy

| Dato | Nelle tracce | Nei dataset esportati |
|---|---|---|
| Documenti personali (patente, passaporto…) | **mai**: non arrivano neppure ai modelli | mai |
| Esperto "pratiche" | sì | **escluso sempre** |
| Nomi dei profili e quelli passati con `--names` | sì | sostituiti con nomi finti stabili |
| Email, telefoni, IBAN, codici fiscali, indirizzi | sì | sostituiti |
| Riepiloghi di Health Connect (nel quadro della giornata) | sì | esperti `nutritionist` e `personal_trainer` **esclusi per default**: entrano solo chiesti per nome (`--experts nutritionist`), con un avviso |
| Contenuto delle email lette dagli esperti | sì | `comunicazioni` e `briefing` **esclusi per default**: entrano solo chiesti per nome, con un avviso |

Per spegnere del tutto la raccolta: `TRACES=off`. Le tracce si cancellano da sole dopo 365 giorni.

Due consigli pratici:
- prima di addestrare su RunPod "Community", apri a caso 20 righe di `train.jsonl` e controlla che non ci sia
  niente di riconoscibile. L'anonimizzazione con regex è buona, non perfetta;
- se addestri sul **server di casa**, i dati non escono mai: è il motivo migliore per averlo.

---

## 16. Test

```bash
python -m pytest -q tests/test_router_model.py tests/test_traces.py tests/test_sft.py
```

| Test | Cosa garantisce |
|---|---|
| `test_ngrammi_robusti_ai_refusi_e_agli_accenti` | "agneda" ≈ "agenda", accenti normalizzati |
| `test_decisione_soglie_e_combinazioni` | soglia, margine, due esperti, richieste doppie, "nessuno" incerto |
| `test_salva_carica_e_prevede` | salvataggio, `ready`, risposte brevi a una domanda |
| `test_router_con_modello_locale` | shadow chiama Groq e registra; on salta Groq; risposta a domanda → Groq |
| `test_traccia_e_giudizi` | giudizi solo sui propri messaggi, qualità, messaggi ricostruibili |
| `test_correzione_implicita` | "No, intendevo…" segna il turno prima, non le risposte vecchie |
| `test_feedback_dall_app` | `chat.feedback` aggiorna, toglie, rifiuta dati non validi |
| `test_modello_locale_con_riserva_groq` | LoRA → se fallisce Groq; esperti senza LoRA su Groq |
| `test_tracce_salvate_dopo_il_turno` | solo risposte con testo e traccia |
| `test_anonimizzazione` | nomi, email, telefoni, IBAN, CF, indirizzi; nomi finti stabili |
| `test_formato_chat_con_tool` | conversione con tool_calls e risultati, anonimizzazione degli argomenti |
| `test_build_qualita_divisione_e_mix` | scarti, test stabile, mix generale al 20% |
| `test_giudice_e_soglia` | lettura del verdetto, correzione della posizione, soglia |
| `test_script_esportazione` | lo script vero su un database vero |

---

## 17. Domande frequenti

**Perché le tracce salvano il contesto del turno (quadro della giornata, profilo, ricordi)?**
Perché è quello che l'esperto ha visto. Un adattatore addestrato senza contesto imparerebbe a rispondere senza
guardare l'agenda o il meteo, cioè a inventare.

**Per nutrizionista e personal trainer la risposta nella traccia è quella "grezza"?**
Sì: la traccia contiene la conversazione dell'agente. Il passaggio successivo (il formatter che trasforma la
risposta in un piano strutturato) resta su Groq. L'adattatore impara a ragionare e scrivere come l'esperto; il
formato del piano lo garantisce il codice.

**Posso usare le risposte di Groq per addestrare i miei modelli?**
Controlla i termini d'uso del fornitore del modello che fa da insegnante prima di distillare, e preferisci
modelli con licenza aperta (Qwen e gpt-oss sono Apache 2.0). In ogni caso il valore maggiore viene dai tuoi
giudizi e dalle tue correzioni, che sono dati tuoi.

**Quanti dati servono prima di iniziare?**
`export_sft.py --stats`: per il primo adattatore (cuoco) aspetta almeno 300–500 risposte "ok" o "good", meglio
se con molti 👍. Per il router bastano poche settimane in shadow.

**E se un adattatore peggiora dopo un aggiornamento?**
Togli l'esperto da `EXPERT_MODELS` e riavvia: torna su Groq. Tieni le versioni degli adattatori con nomi diversi
(`cuoco-2027-01`) per poter tornare indietro.
