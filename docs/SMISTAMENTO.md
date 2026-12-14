# Smistamento: ogni richiesta all'esperto giusto, e la risposta arriva sempre

## Il problema da cui siamo partiti
"Quali container si sono fermati?" → Alfred: «serve il DevOps, li sta già controllando, le arriverà la risposta».
Non arrivava niente: il router non aveva scelto DevOps, quindi aveva risposto Alfred, che non ha gli strumenti del
server e non poteva passare il lavoro a nessuno. La frase era inventata.

## Come funziona adesso: quattro reti, una dopo l'altra

```
messaggio
  │
  ▼
1. router (modello grande o router locale) ── capisce il senso, decide quasi sempre lui
  │ nessun esperto?
  ▼
2. parole chiave per ogni dominio (routing_cues.py)
  │ ancora nessuno?
  ▼
3. somiglianza di significato con le frasi di esempio (semantic_router.py)
  │ ancora nessuno? risponde Alfred…
  ▼
4. …che se serve un esperto lo INGAGGIA (delegate.py): lavora in background, la risposta arriva in chat
   (+ rete finale: se Alfred promette senza ingaggiare, il servizio ingaggia lui)
  │
  ▼
ogni ingaggio diventa un esempio per il router → la volta dopo sceglie subito l'esperto giusto
```

### 1. Il router
Invariato: `Brain.route` → `_route_inner` (router locale se sicuro, altrimenti il modello grande). Le reti
speciali di prima restano: `project_guard` (Officina: CAD, ologrammi, progetti) e `training_guard` (spostare un
allenamento va sulla scheda del Personal Trainer, non in agenda).

### 2. Parole chiave per ogni dominio — `alfred_agents/routing_cues.py`
- `CUES`: per ognuno dei 18 esperti (l'Officina ha già `project_guard`) le parole che lo indicano **senza dubbi**.
  Esempi: agenda → "appuntamento", "calendario", "quando sono libero"; comunicazioni → "mail", "allegato",
  "newsletter"; finanze → "quanto ho speso", "abbonamenti"; devops → "container", "log", "deploy", "il server".
- `EXCLUDE`: i casi in cui le parole ingannano ("salvalo sul server" non è lo stato del server; "esami del sangue"
  non è lo Studio; "ricetta del piano" è del Nutrizionista, non del Cuoco).
- `ALFRED_OWN`: i lavori di Alfred in persona non si toccano (ricerca approfondita, rapporti, autorizzazioni e
  regole, domande di cultura generale "cos'è…", "chi è…").
- Si applica **solo se il router non ha scelto nessuno**: la decisione del router non viene mai sovrascritta.
  Eccezione: un incidente sul server (`DEVOPS_INCIDENT`: container fermato, backend giù, errori nei log…) aggiunge
  DevOps anche accanto ad altri esperti.
- Massimo tre esperti, nell'ordine in cui compaiono nella frase ("prenota il ristorante e mettilo in agenda" →
  concierge, agenda).

Le parole sono strette apposta: meglio un esperto in meno (ci pensano le reti 3 e 4) che uno sbagliato.

### 3. Somiglianza di significato — `alfred_agents/semantic_router.py`
Per le frasi che non contengono nessuna parola della tabella ("il sito non si apre").
- Lo stesso modello di embedding della memoria (FastEmbed, sul server: nessuna chiamata a Groq, pochi ms).
- Banca di frasi: gli esempi della skill di Alfred (`  - devops: "com'è il server?", …`), il seme
  `alfred_agents/data/router_seed.jsonl` (con le frasi "nessun esperto": saluti, cultura generale) e le frasi
  imparate `DATA_DIR/router_seed_learned.jsonl`. Il file imparato si rilegge da solo quando cambia.
- Decisione sui 5 vicini più simili: l'esperto vincente deve superare `ROUTER_SEMANTIC_THRESHOLD` (0,62) **e**
  staccare di `ROUTER_SEMANTIC_MARGIN` (0,06) la frase "nessun esperto" più simile. Se il messaggio somiglia tanto a
  una chiacchiera quanto a una richiesta, non cambia niente. Un secondo esperto si aggiunge solo se è quasi alla pari.
- Non scatta sulle risposte a una domanda di Alfred ("sì", "il secondo"): lì conta la cronologia.
- Se l'embedding non è disponibile, si salta senza errori.
- Taratura sui dati veri: `docker compose exec alfred python scripts/semantic_router_check.py` (per ogni soglia:
  giuste, sbagliate, lasciate ad Alfred, chiacchiere mandate a un esperto). Spegnerla: `ROUTER_SEMANTIC=off`.

Nel log: `Smistamento corretto (parole chiave): ['devops'] (era alfred)` oppure
`Smistamento corretto (significato): ['devops'], somiglianza 0.78 contro 0.31, vicino «perché alfred_backend è giù?»`.

### 4. Alfred ingaggia l'esperto — `alfred_agents/delegate.py`
Nuovo strumento di Alfred: `ingaggia_esperto(esperto, compito)`.
1. Accetta il nome, l'etichetta o un alias ("DevOps", "Nutrizionista", "posta"); non ingaggia due volte lo stesso
   esperto nello stesso turno e al massimo due esperti per turno.
2. Alfred risponde subito: «Ho ingaggiato DevOps, signore: tra poco la risposta».
3. `AlfredService.delegate` avvia `_run_delegated`, che parte **appena finito il turno** (stesso lucchetto
   dell'utente): l'esperto vede la conversazione fino alla domanda dell'utente, più il compito.
4. L'app mostra «DevOps sta scrivendo…»; l'esperto lavora con i suoi strumenti e le stesse regole di sempre
   (email, prenotazioni, riavvii, cancellazioni → card da confermare).
5. La risposta arriva in chat con l'etichetta dell'esperto (in coda se il telefono è scollegato), finisce nella
   cronologia (si può rispondere: "riavvialo") e, se nessuna app è aperta, arriva una **push**.
6. Se l'esperto fallisce o supera `DELEGATE_TIMEOUT` (300 s) arriva comunque un messaggio che lo dice.

**Rete finale — `AlfredService.keep_promise`**: se Alfred scrive "tra poco arriva", "sta controllando", "le farò
sapere", "ho ingaggiato…" **senza** aver chiamato lo strumento (né avviato una ricerca), il servizio capisce di chi
si tratta (parole della domanda → significato → esperto nominato nella risposta) e lo ingaggia lui. Così una
promessa di Alfred viene sempre mantenuta.

Le istruzioni (`skills/_carattere.md`, `skills/alfred/SKILL.md`): esperto mancante → `ingaggia_esperto`; la
promessa "tra poco la risposta" solo dopo averlo chiamato davvero.

### L'apprendimento
Ogni ingaggio significa che il router aveva sbagliato. Quindi (`AlfredService._learn_route`):
- la frase va subito in `router_seed_learned.jsonl` → la rete 3 la usa **già dal messaggio dopo**;
- va in `router_log` con origine `correction` → `scripts/train_router.py` la usa con peso pieno e le dà ragione
  sulla decisione sbagliata del modello grande (il router locale impara al prossimo addestramento);
- la **revisione notturna** (`review.py`) conta gli ingaggi del giorno e propone una lezione per il router
  ("Richieste come «quali container si sono fermati?» vanno a DevOps"): entra nelle istruzioni del router solo se
  la approvi dalla card.

Corretto anche un errore di `train_router.py`: le frasi imparate dalla revisione notturna (origine `learned`) non
avevano un peso e avrebbero fatto fallire l'addestramento.

## File
| File | Cosa fa |
|---|---|
| `alfred_agents/routing_cues.py` | tabella delle parole per dominio, eccezioni, `domain_guard` |
| `alfred_agents/semantic_router.py` | banca di frasi, embedding, decisione con soglia e margine |
| `alfred_agents/delegate.py` | strumento `ingaggia_esperto` |
| `alfred_agents/brain.py` | `route()`: router → reti speciali → tabella → significato |
| `alfred_agents/graph.py` | `run_assignment`: un esperto al lavoro (nel grafo e negli ingaggi) |
| `alfred_agents/service.py` | `delegate`, `_run_delegated`, `_learn_route`, `keep_promise`, `_PROMISE` |
| `alfred_agents/review.py` | `append_seeds`, `corrections`, lezione notturna per il router |
| `scripts/semantic_router_check.py` | taratura delle soglie sui dati veri |
| `config.py`, `.env.example` | `ROUTER_SEMANTIC*`, `DELEGATE_TIMEOUT` |

## Test
- `tests/test_routing_cues.py`: per ogni esperto le frasi che gli devono arrivare; falsi allarmi (meteo, saluti,
  "cos'è un mosfet?", file salvati sul server, link, certificato medico, esami del sangue, albero di Natale);
  tabella che copre tutti gli esperti; tabella solo se il router non ha scelto; incidente sul server; logica di
  soglia e margine; frase imparata che vale subito; embedding rotto che non blocca.
- `tests/test_delegate.py`: percorso completo con il protocollo dell'app — Alfred ingaggia DevOps e la risposta
  arriva; promessa senza ingaggio mantenuta lo stesso; esperto che fallisce → messaggio comunque; saluto senza
  ingaggi; nomi, alias, doppioni e limite dello strumento.
- `tests/test_autonomy.py`: ingaggi → lezione notturna per il router (solo con approvazione); esempi senza doppioni.

## Verifica sul server
```
cd /opt/alfred_ai
docker compose logs --since 1h alfred | grep -iE "smistamento corretto|ingaggi|ROUTER"
```
- `Smistamento corretto (parole chiave|significato)`: una rete ha corretto il router.
- `Alfred ha ingaggiato devops` e poi `Ingaggio di devops per … completato`: l'ingaggio è andato.
- `Alfred ha promesso una risposta senza ingaggiare: ingaggio … automaticamente`: è scattata la rete finale.
