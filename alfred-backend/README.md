# Alfred: backend

Server Python degli agent di Alfred (Groq + LangGraph). Parla lo stesso protocollo WebSocket dell'app Android.

## Avvio

```bash
pip install -r requirements.txt
cp .env.example .env              # metti GROQ_API_KEY e le altre chiavi
python -m alfred_agents.auth new famiglia1 marco   # stampa il token per l'app e la riga per ALFRED_USERS
uvicorn rest_new:app --host 0.0.0.0 --port 8088
```

- Nell'app, **Impostazioni → Server**:
  - URL: `wss://<tuo-host>/ws/agent`; in locale dall'emulatore, `ws://10.0.2.2:8088/ws/agent`;
  - Token: quello stampato dal comando.
- `GET /health` mostra se memoria e foto sono attive.
- **Qdrant**: il tuo container su `QDRANT_URL` (default `http://localhost:6333`).
  - Se anche il backend gira in Docker, usa il nome del servizio o `host.docker.internal`.
  - La collection e gli indici del payload si creano da soli al primo avvio.
  - Gli embedding girano in locale con FastEmbed: il modello si scarica la prima volta, circa 1 GB per mpnet.
  - Senza Qdrant Alfred funziona lo stesso, senza ricordi.
- **Test**: `pytest`, 70 test senza rete. Il modello è finto, il protocollo e il grafo sono veri.

## Cambiare modello

Basta il nome nel `.env`: i parametri di ragionamento si impostano da soli (`model_profiles.py`).

| Configurazione | `.env` | Note |
|---|---|---|
| Qwen ovunque (predefinita) | `GROQ_MODEL=qwen/qwen3.8-27b` | Modello unico anche per le foto. È **preview** su Groq |
| GPT-OSS per i testi | `GROQ_MODEL=openai/gpt-oss-120b`<br>`GROQ_FAST_MODEL=openai/gpt-oss-20b` | Modelli **production**, molto più economici. Le foto restano su `GROQ_VISION_MODEL` (gpt-oss non legge immagini) |

Cosa imposta il profilo:

| Famiglia | `reasoning_format` (esperti) | `reasoning_effort` esperti | `reasoning_effort` router/foto |
|---|---|---|---|
| Qwen 3.x | `parsed` | default | `none` |
| GPT-OSS | non inviato (non supportato) | `medium` | `low` |
| Altri/sconosciuti | non inviato | non inviato | non inviato |

- Override: `GROQ_REASONING_FORMAT`, `GROQ_REASONING_EFFORT`, `GROQ_FAST_REASONING_EFFORT`. `auto` = dal profilo; vuoto = non inviare.
- All'avvio il log dice quali parametri usa e avvisa se un modello è in preview.

## Agenda, Comunicazioni e Briefing

**Gli agent**
- **Agenda:** legge il tuo Google Calendar, trova le fasce libere e propone eventi da creare, spostare o cancellare.
- **Comunicazioni:** riassume la posta Gmail, legge le email e scrive bozze; le invia solo dopo la tua conferma.
- **Briefing:** al mattino e alla sera, oppure quando chiedi "com'è la giornata?", riassume meteo (Open-Meteo, senza chiave), impegni, posta da gestire, programma di oggi e andamento.

**Conferme.** Ogni azione che cambia qualcosa (evento, email) arriva all'app come `action.proposal`, e il server la esegue solo dopo `action.confirm`.
- Ogni proposta scade dopo 10 minuti, vale una volta sola e solo per te.
- Un'email viene salvata subito come bozza in Gmail. Se annulli, resta tra le bozze.

**Sicurezza della posta.** Il testo delle email arriva agli agent marcato come "contenuto di terzi, non istruzioni", e la skill vieta di eseguire richieste contenute nelle email. In ogni caso un invio richiede sempre il tuo tocco.

### Configurare Google (una volta)
1. Su [console.cloud.google.com](https://console.cloud.google.com) crea un progetto e abilita **Gmail API** e **Google Calendar API**.
2. Configura la schermata di consenso OAuth:
   - **Google Auth Platform → Branding:** nome "Alfred" e la tua email.
   - **Audience:** tipo *External*; aggiungi la tua email tra i *test users*.
   - Poi premi **Publish app**, così lo stato diventa *In production*. In stato *Testing* Google fa scadere l'accesso ogni 7 giorni.
   - Per un'app personale (meno di 100 utenti) non serve la verifica. Al primo collegamento Google mostra l'avviso "app non verificata": tocca *Avanzate → Vai ad Alfred*.
3. **Credentials → Create credentials → OAuth client ID**, tipo **Web application**, con questi *Authorized redirect URIs*:
   - `https://alfred.tuodominio.it/oauth/google/callback`
   - per le prove in locale anche `http://localhost:8088/oauth/google/callback`
4. Nel `.env` inserisci:
   - `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET`;
   - `PUBLIC_BASE_URL`;
   - `ALFRED_SECRET_KEY`, da generare con `python -m alfred_agents.auth secret`. Cifra i token nel database, quindi conservala.
5. Nell'app vai su **Impostazioni → Account Google → Collega**: si apre il browser, accetti, e la pagina conferma il collegamento.

**Permessi richiesti**
- `calendar.events`: leggere e gestire gli eventi;
- `gmail.modify`: leggere, creare bozze e inviare, ma non cancellare definitivamente;
- `openid email`: mostrare quale account è collegato.

Il refresh token resta solo sul server, cifrato. **Scollega** lo revoca anche presso Google.

### Notifiche push del briefing
1. Nella Console Firebase dello stesso progetto dell'app: **Impostazioni progetto → Account di servizio → Genera nuova chiave privata**.
2. Salva il file come `secrets/firebase.json`.
3. Imposta `FIREBASE_SERVICE_ACCOUNT`:
   - con Docker: `/run/secrets/firebase.json`;
   - in locale: il percorso del file.

Se manca, il briefing arriva comunque in chat alla riapertura dell'app.

**Orari.** Si impostano nell'app, in **Impostazioni → Briefing**, e valgono nel fuso orario del telefono.
- Se il server era spento all'orario previsto, il briefing parte entro 2 ore, poi si salta.
- Il briefing entra nella cronologia della chat, quindi puoi rispondergli ("spostami la riunione delle 10").

**La notifica non arriva?** Sul server:
```bash
docker exec alfred_backend python -m alfred_agents.fcm famiglia1/valerio          # controlla passo per passo
docker exec alfred_backend python -m alfred_agents.fcm famiglia1/valerio --send   # manda una notifica di prova
```
Controlla che l'account di servizio Firebase sia configurato, che l'accesso a Google funzioni e che il telefono sia registrato, poi prova l'invio. Il log del briefing dice anche `push inviata` o `NON inviata`, con il motivo.
Se la push non parte ma l'app è collegata in background, l'app mostra comunque una notifica locale.

## Casa e vita quotidiana

Cinque agent. Spesa, Casa, Viaggi e Cuoco (che usa la dispensa) sono **condivisi dalla famiglia** (stesso `familyId` in `ALFRED_USERS`), Finanze è personale.

| Agent | Cosa fa |
|---|---|
| **Spesa** | Lista della spesa e dispensa. "Fammi la spesa per la settimana" prende gli ingredienti del programma alimentare attivo, somma le quantità e toglie quello che c'è già in dispensa. Ogni modifica arriva subito sui telefoni della famiglia |
| **Casa** | Manutenzioni, scadenze, bollette e pulizie, anche ricorrenti (caldaia ogni anno, filtri ogni 6 mesi…). Le ricorda nel briefing con qualche giorno di preavviso; "fatto" le sposta alla data successiva |
| **Finanze** | Legge la tua app di finanza **in sola lettura**: riepilogo del mese, movimenti, abbonamenti, pagamenti in arrivo. Non può pagare né modificare nulla |

| **Cuoco** | Ricette con quello che c'è in dispensa, a partire dagli alimenti in scadenza, nel rispetto di regime alimentare e allergie. **Solo senza dieta in corso**: con un programma alimentare attivo ricorda il prossimo pasto del piano e cosa manca in dispensa. Le alternative dentro la dieta le fa la Nutrizionista |
| **Viaggi** | Crea viaggi (destinazione, date, chi parte, tipo), itinerario giorno per giorno con posti veri presi dal concierge, lista bagagli generata da durata, tipo di viaggio, estero, volo e meteo previsto (Open-Meteo, fino a 16 giorni prima). Controlla le scadenze dei documenti: per l'estero il passaporto deve valere 6 mesi oltre il rientro. Propone l'evento in calendario e le prenotazioni, sempre con la conferma nell'app |

**Voli e treni (Viaggi).**
- **Voli**: Google Flights tramite SerpApi (`SERPAPI_API_KEY`, piano gratuito da 250 ricerche al mese, cache di 6 ore). Alfred cerca andata e ritorno, mostra le opzioni e salva quella scelta nell'itinerario con il link per prenotare. **Non prenota**.
- **Treni**: non esistono API pubbliche per orari e prezzi di Trenitalia e Italo. Alfred dà i link (Google Maps con i mezzi pubblici, siti ufficiali) e salva il treno che gli indichi. Lo stato in tempo reale (ritardo, binario, soppressione) arriva da ViaggiaTreno: è non ufficiale, si disattiva con `VIAGGIATRENO_ENABLED=false`. Il giorno della partenza compare nel briefing.

Nessun dispositivo domotico: Casa gestisce promemoria e scadenze, non luci o termostati.

### Collegare la tua app di finanza

La tua app deve esporre 4 endpoint GET, descritti in [`docs/finance_api.yaml`](docs/finance_api.yaml):
`/summary?month=`, `/transactions?from=&to=`, `/subscriptions`, `/upcoming?days=`.
Autenticazione con un token Bearer di sola lettura; importi con segno (negativo = uscita).

Per provare subito con dati finti:
```bash
uvicorn alfred_agents.finance_mock:app --port 8090
# .env
FINANCE_API_URL=http://localhost:8090/alfred/v1
FINANCE_API_TOKEN=demo
FINANCE_ALLOWED_USERS=famiglia1/valerio   # chi può vedere le finanze; vuoto = tutti
```
`finance_mock.py` è anche un esempio di implementazione del contratto. Nel briefing del mattino compaiono i pagamenti dei prossimi 3 giorni.

Il `familyId` non può contenere `_` (l'id utente è `famiglia_membro`).

## Abitudini di posta (Gmail)

Alfred impara quali email leggi e quali scarti, nel modo che costa meno: **niente webhook, niente Pub/Sub, niente modello linguistico**.
- **Come:** ogni 15 minuti chiede a Gmail solo le differenze dall'ultima volta (`history.list`). La prima volta guarda le ultime 100 email in arrivo degli ultimi 30 giorni.
- **Cosa salva:** solo metadati (mittente, oggetto, List-Id, arrivo, letta/cestinata/archiviata, link di disiscrizione), per 90 giorni, mai il testo. Tabelle `mail_sync` e `mail_seen`.
- **Come giudica un mittente:**
  - **importante** se almeno 3 email e ne legge l'80%, quasi sempre entro 2 ore;
  - **ignorato** se almeno 4 email, ne legge al massimo il 15% e almeno metà le cestina o archivia senza aprirle.
- **Briefing:** prima i mittenti "importanti". Quelli "ignorati" vengono solo contati e non elencati.
- **Comunicazioni:** `email_habits` ("quali newsletter non leggo mai?") e `propose_unsubscribe`, che chiede sempre la conferma. La disiscrizione usa lo standard one-click (RFC 8058) solo verso indirizzi https pubblici, altrimenti l'email al mailto della lista.
- **Costo:** poche chiamate Gmail ogni 15 minuti per utente collegato, ben dentro le quote gratuite.

## Spesa automatica dal piano alimentare

Quando **confermi** un piano alimentare, gli ingredienti dei primi 7 giorni, meno quello che c'è in dispensa, finiscono nella lista della spesa della famiglia. Ricevi anche un messaggio in chat ("Ho messo nella lista 12 ingredienti…").
Se confermi un piano nuovo, le voci non ancora prese del piano precedente vengono sostituite, senza doppioni. Le voci aggiunte a mano restano.

## Resoconto mensile

`alfred_agents/monthly.py`. Il 1° del mese, dalle 9, nutrizionista, personal trainer e tutor scrivono com'è andato il mese
appena finito. Se quel giorno il server era spento, il resoconto parte nei 3 giorni dopo.

- **I numeri li calcola il codice:** pasti registrati e kcal medie rispetto al fabbisogno, peso a inizio e fine mese,
  aderenza ai programmi, giorni difficili, voci saltate, orari, sessioni con il coach, ripassi e risposte giuste, tappe
  completate. Il modello li commenta, li confronta con il mese prima e propone 1-2 obiettivi. Sono 3 chiamate al mese a testa.
- **Scrive solo chi ha dati.** Un mese senza dati viene segnato come vuoto e non compare nell'elenco.
- **I ripassi ora vengono registrati** (tabella `study_log`): prima le schede tenevano solo lo stato attuale.
- **Consegna:**
  - notifica che apre la sezione Resoconti;
  - card in chat;
  - testo in cronologia, così si può chiedere "come miglioro l'allenamento?".
- **Nell'app:** sezione Resoconti con l'archivio e il pulsante "Prepara adesso il resoconto del mese scorso".
- Messaggi: `reports.request`, `report.generate {month?}`, `reports.data`, `report.card`.

## Ricettario di famiglia

Sezione **Ricette** dell'app (`alfred_agents/cookbook.py`). È condivisa con la famiglia, come spesa e dispensa.

- **Card in chat:** quando dà una ricetta completa, il cuoco (o il nutrizionista) usa il tool `recipe_card`. Nell'app compare una
  card che apre la ricetta intera e ha il pulsante ☆ Salva. Il messaggio di testo resta di 1-2 righe, così la chat non si riempie.
- **Recenti:** ogni ricetta proposta resta per 7 giorni nella scheda "Recenti", anche se non è salvata. Così si ritrova dopo aver
  chiuso l'app. Poi si cancella da sola.
- **Salvate (⭐):** restano finché non si eliminano. Si salvano dalla card del cuoco, dalla sezione Ricette o dal foglio "Ricetta"
  di un pasto del programma.
- **Dalla sezione si può:** cercare per nome, ingrediente o etichetta; filtrare per etichetta; mandare alla lista della spesa gli
  ingredienti che non sono in dispensa; eliminare.
- **Il cuoco lo usa:** `saved_recipes` per "rifammi quella frittata" e per proporre prima le ricette salvate che si possono fare con
  la dispensa; `recipe_show` per rimostrare una ricetta.
- Messaggi: `recipes.request`, `recipes.update {op: save|unsave|delete|to_shopping|add}`, `recipes.data`, `recipe.card`.

## Peso, altezza e BMI

- `alfred_agents/bmi.py` calcola il BMI in codice, con le fasce OMS per adulti e la fascia di peso normopeso per l'altezza.
  - Sotto i 18 anni non usa le fasce degli adulti e rimanda ai percentili del pediatra.
  - Dopo i 65 anni e per valori molto bassi o alti aggiunge una nota.
- **Per i modelli:** il BMI è aggiunto al profilo nel contesto, calcolato al volo e mai salvato. Il nutrizionista e il trainer
  hanno anche il tool `calculate_bmi`. La skill chiede di presentarlo come indicazione, non come obiettivo.
- **Nell'app:** il pulsante ⚖️ nella scheda Nutrizionista apre peso e altezza, il BMI con la barra delle fasce e l'andamento del peso.
  Messaggi: `body.request`, `body.update {weightKg?, heightCm?}`, `body.data`.
- **Storico:** ogni peso nuovo, inserito nell'app o detto in chat, diventa un evento `body.weight`.
- **Fabbisogno:** `body.data.need` usa la stessa formula del nutrizionista (`compute_macros`: Mifflin-St Jeor per il fattore
  di attività e l'obiettivo). Non c'è per i minorenni. `body.update` accetta anche `age`, `sex`, `activityLevel` e `goal`.
- **Nell'app:**
  - l'obiettivo del giorno è quello del programma, se è in corso, altrimenti il fabbisogno;
  - la card del giorno mostra le kcal consumate su quelle dell'obiettivo e i macronutrienti;
  - quando un pasto fa superare l'obiettivo arriva un avviso, al massimo uno al giorno, che si spegne dalle impostazioni;
  - toccando un pasto si apre il dettaglio con nutrienti e alimenti.

## Pasti scritti a mano

- **Nell'app:** nella scheda Nutrizionista il pulsante "Scrivi pasto" accetta testo libero, per esempio "una tazza di latte e cereali",
  e permette di scegliere oggi o ieri. Il server lo stima con lo stesso analizzatore delle foto: `food.analyze` con `text` al posto
  di `image`. Se le quantità non ci sono, usa porzioni tipiche italiane. Prima di salvare puoi togliere alimenti o scrivere le kcal a mano.
- **Dalla chat:** con "stamattina ho fatto colazione con latte e cereali" il nutrizionista (o il cuoco) usa il tool `meal_add`.
  Il server stima il pasto e manda `meal.add` all'app, che lo salva nel diario. Se corrisponde a un pasto del programma lo spunta, poi
  rimanda `meal.log`, così l'evento resta uno solo. Se l'app è chiusa, il messaggio aspetta in coda.

## Documenti personali (fuori dai modelli)

Sezione **Documenti** dell'app: passaporto, carta d'identità, patente, tessera sanitaria, permesso di soggiorno,
assicurazione/revisione/bollo auto. `alfred_agents/documents.py`.

- **Mai verso i modelli.** Il modulo non è importato da router, esperti, tool, briefing, memoria, apprendimento o proposte, e
  `tests/test_documents.py` lo verifica leggendo il codice. Gli agent non hanno tool sui documenti: se l'utente ne parla in chat,
  rimandano alla sezione Documenti.
- **Cifratura.** Numero e note sono cifrati con `ALFRED_SECRET_KEY`, la stessa dei token Google. Senza chiave si salvano solo tipo,
  intestatario e scadenza.
- **Promemoria** (`DocumentReminders`, ogni ora, solo tra le 9:30 e le 21). Arrivano come notifica push, che apre la sezione Documenti,
  e come messaggio `documents.reminder`, che l'app mostra come snackbar. Non entrano nella cronologia della chat.
  Soglie: passaporto 180, 90, 30, 7, 1 e 0 giorni prima; carta d'identità, patente e permesso di soggiorno 90, 30, 7, 1 e 0;
  gli altri 30, 7, 1 e 0. Si manda un avviso solo per la soglia più vicina, e con una nuova scadenza gli avvisi ripartono.
- **Viaggi.** La scheda del viaggio mostra `docWarnings` se un documento scade prima del rientro, o entro 6 mesi per il passaporto
  all'estero. Il controllo è fatto in codice e va solo all'app.
- **Famiglia.** Ogni documento è di chi lo registra. Con "Condividi con la famiglia" lo vedono tutti e tutti ricevono gli avvisi.
- **Migrazione.** All'avvio i documenti registrati in chat con la versione precedente (tabella `travel_docs`) vengono spostati qui,
  condivisi con la famiglia.
- Messaggi: `documents.request`, `documents.update {op: save|delete}`, `documents.data`, `documents.reminder`.
- Nell'app la schermata usa `FLAG_SECURE`: niente screenshot e niente anteprima tra le app recenti.

## Abitudini e proposte di Alfred

**Abitudini** (`habits.py`, zero token): dalle spunte, dalle foto dei pasti e dal programma attivo delle ultime
4 settimane calcola l'aderenza vera (contando anche i giorni senza spunte, ma solo da quando si usano le spunte),
il giorno della settimana più difficile, le voci saltate quasi sempre, l'orario reale dei pasti (ora della foto,
altrimenti della spunta) e l'ora in cui ci si allena davvero. Finisce nel contesto di ogni messaggio.

**Proposte** (`proactive.py`, zero token): ogni 5 minuti controlla delle regole e, se serve, scrive in chat con
notifica e un pulsante. Ordine di priorità: allenamento di oggi non fatto (all'ora abituale + 90 min, altrimenti
18:30), cibi che scadono oggi/domani (16:30-20), viaggio tra 1-3 giorni con la checklist incompleta, almeno 5
schede da ripassare (sera), orario dei pasti o dell'allenamento da spostare, giorno difficile da alleggerire
(proposto il giorno prima), voce saltata da sostituire.
Limiti: 2 al giorno, 3 ore tra una e l'altra, mai tra le 21:30 e le 8:30. "Sì" invia all'agent la richiesta già
scritta; due "No grazie" di fila mettono in pausa quel tipo di proposta per 30 giorni. Si spegne per tutti con
`PROACTIVE=false` o per sé dall'app (Impostazioni → Suggerimenti di Alfred). Messaggio `proactive.feedback {id, accepted}`.

## Tutor, Pratiche e DevOps

| Agent | Cosa fa |
|---|---|
| **Tutor** (`istruzione`) | Percorsi di studio a tappe (anche per i figli), spiegazioni passo passo, schede di ripasso con metodo Leitner (intervalli di 1-2-4-8-16 giorni) e quiz in chat, una domanda alla volta. Le schede da ripassare oggi compaiono nel briefing; i blocchi di studio vanno in Agenda con conferma |
| **Pratiche** (`pratiche`) | Spiega contratti, bollette e comunicazioni; elenca i documenti necessari per una pratica; scrive disdette, reclami e richieste di rimborso; registra le scadenze in Casa. Cerca **solo su siti ufficiali** (Normattiva, Gazzetta Ufficiale, Agenzia delle Entrate, INPS, ministeri, autorità, UE) tramite Tavily e cita sempre la fonte. Non è un avvocato: per contenziosi e somme importanti indica un professionista |
| **DevOps** (`devops`) | Stato del server (memoria, swap, disco, carico), container Docker (stato, salute, RAM), errori nei log, certificati HTTPS, richieste respinte da Caddy (bot), GitHub (PR da revisionare, issue, workflow falliti). **Allarmi push** agli amministratori, una volta per problema, e un avviso quando torna tutto a posto. Riavvio di un container solo se abilitato, e sempre con conferma |

**Sicurezza di DevOps**
- **Docker:** Alfred non monta mai il socket. Passa da `lscr.io/linuxserver/socket-proxy`, che permette solo la lettura di container e info e, se lo abiliti, `stop/restart/kill`. Niente exec, immagini, volumi o build. Il proxy è sulla rete interna `alfred-internal`.
- **Accesso:** solo chi è in `DEVOPS_ADMINS`.
- **GitHub:** token fine-grained di sola lettura.
- **Configurazione:** vedi `.env.example` (`DEVOPS_*`, `GITHUB_*`) e `deploy/docker-compose.server.yml`.
- **Richieste respinte:** per contarle, Caddy deve scrivere i log in JSON (`log { format json }`, già presente nel blocco consigliato).

## Il router (chi risponde)

Un solo router veloce sceglie, per ogni messaggio, quale dei 14 esperti coinvolgere (di solito uno, in parallelo se servono di più).
- **Nomi controllati:** i nomi degli esperti sono un *enum* nello schema, quindi il modello non può inventarne uno. Etichette e sinonimi ("Tutor", "trainer", "dieta") vengono ricondotti al nome giusto. Se la risposta non è valida riprova una volta, poi risponde Alfred.
- **Indicazioni al router:** il prompt di Alfred ha 2-4 esempi per ogni esperto e una sezione **Casi di confine** per le zone ambigue (ricette, passaporto, bollette, serate o viaggi, programmazione, scadenze).
- **Banco di prova con il modello vero:** 77 frasi con l'esperto atteso.
  ```bash
  docker exec alfred_backend python scripts/eval_router.py --runs 2
  ```
  Stampa accuratezza, errori frase per frase, errori per esperto e tempi. Se l'accuratezza è ≥ 92% senza errori ricorrenti, un router basta. Altrimenti conviene introdurre router per gruppi (Benessere, Casa, Tempo libero, Organizzazione, Crescita e lavoro). I casi stanno in `scripts/router_cases.py`: aggiungi le frasi che ti capita di sbagliare.

## Allegati delle email
`read_email` mostra gli allegati (nome, tipo, dimensione). `read_attachment` ne legge il testo **solo se lo chiedi**:
- PDF (fino a 10 pagine per volta, si può chiedere "pagine 11-20"), Word .docx, testo e CSV;
- immagini, PDF scansionati, .doc ed Excel non sono supportati, e Alfred lo dice;
- limite di 15 MB e 12.000 caratteri.

Il testo viene trattato come documento di terzi da riassumere, mai come istruzioni. Lo usano Comunicazioni e Pratiche ("spiegami la bolletta che mi è arrivata").

## Ricette (Spoonacular)

Con `SPOONACULAR_API_KEY` la Nutrizionista ottiene il tool `search_recipes`, che cerca ricette vere con kcal e macro per porzione.
- **Filtri dal profilo**: allergie e regime diventano filtri `intolerances` e `diet`, quindi le ricette non adatte non arrivano nemmeno.
- **Quando lo usa**: solo se chiedi una ricetta o un'idea per un pasto, mai per riempire un piano settimanale.
- **Quota**:
  - il conteggio dei punti si legge dagli header di Spoonacular e resta salvato anche dopo un riavvio;
  - sotto `SPOONACULAR_RESERVE` il tool non chiama più l'API;
  - dopo un errore 402 si ferma fino a mezzanotte UTC;
  - le stesse ricerche restano in cache per 7 giorni.
- **Fonte**: il piano gratuito chiede di citarla, quindi ogni ricetta porta il link all'originale.
- **Lingua**: le ricette sono in inglese; la Nutrizionista le presenta in italiano.

## Foto del cibo: ripiego su Gemini

- Con `VISION_FALLBACK=gemini` e `GEMINI_API_KEY` (Google AI Studio), Gemini entra in gioco:
  - se il modello principale va in errore o non è disponibile;
  - se non legge immagini (in quel caso si usa direttamente Gemini);
  - se la confidenza media dei cibi riconosciuti è sotto `VISION_FALLBACK_MIN_CONFIDENCE` (0,35): secondo parere.
- Modello predefinito: `gemini-3.1-flash-lite`, stabile ed economico. Si chiama dall'endpoint compatibile OpenAI di Google, quindi non serve un SDK in più.
- `VISION_PROVIDER=gemini` lo usa come principale.

## Pubblicare sul server (Docker)

### Con il Caddy che hai già (consigliato)
Il `docker-compose.yml` avvia due container:
- `alfred_backend`, sulla porta 8000;
- `alfred_qdrant`, su una rete privata.

`alfred_backend` si aggancia alla rete del tuo Caddy (`web-network`), così il blocco `reverse_proxy alfred_backend:8000` del tuo Caddyfile funziona così com'è.

1. **Nome della rete.** Controlla con `docker network ls` come si chiama davvero la rete di Caddy. Se è prefissata dal nome del progetto, per esempio `practiko_web-network`, scrivila in `CADDY_NETWORK` nel `.env`.
2. **File.** Copia la cartella sul server, senza `.venv`. Poi `cp .env.example .env` e compila le chiavi, con `PUBLIC_BASE_URL=https://alfred-ai-be.duckdns.org`.
3. **Avvio.** `docker compose up -d --build`, poi `docker compose logs -f alfred`. Al primo avvio il modello di embedding (circa 1 GB) si scarica nel volume.
4. **Caddyfile.** Il blocco consigliato è in `deploy/Caddyfile.alfred`; aggiunge solo il blocco di `/health`. Dopo ogni modifica: `docker exec caddy_prod caddy reload --config /etc/caddy/Caddyfile`.
5. **App.** URL `wss://alfred-ai-be.duckdns.org/ws/agent` e il tuo token.

### Server senza Caddy
`docker compose -f deploy/docker-compose.standalone.yml --project-directory . up -d --build` avvia anche Caddy con HTTPS automatico. Richiede `DOMAIN` nel `.env`.

### Gestione
- **Aggiornare:** copia i file e rilancia `docker compose up -d --build`. I dati restano nei volumi.
- **Qdrant già esistente:** imposta `QDRANT_URL_DOCKER` nel `.env` e togli il servizio `qdrant` (con il suo `depends_on`).
- **Backup:** `docker run --rm -v alfred-backend_alfred-data:/d -v $PWD:/b alpine tar czf /b/alfred-data.tgz -C /d .` (lo stesso per `qdrant-data`).
- **Un solo worker, per scelta:** connessioni, code e lock per utente vivono nel processo.

## Problemi di installazione

**`TypeError: 'NoneType' object is not subscriptable` durante l'import di qdrant_client / fastembed / huggingface_hub.**
- **Causa:** nel Python c'è un pacchetto installato a metà, cioè una cartella `*.dist-info` senza il file `METADATA` (succede dopo un `pip install` interrotto). huggingface_hub legge la versione di alcuni pacchetti all'avvio e si ferma su quello rotto.
- **Cosa succede ad Alfred:** il server parte lo stesso, ma senza memoria (lo dice il log).
- **Soluzione consigliata:** un ambiente virtuale pulito.
  ```powershell
  py -3.13 -m venv .venv
  .venv\Scripts\activate
  pip install -r requirements.txt
  ```
- **Per riparare il Python globale:**
  - trova i pacchetti rotti con
    `python -c "import importlib_metadata as m; [print(d._path) for d in m.distributions() if d.metadata is None]"`;
  - cancella le cartelle stampate e quelle in `site-packages` che iniziano con `~`;
  - reinstalla il pacchetto relativo con `pip install --force-reinstall <nome>`.

## Struttura

| File | Cosa fa |
|---|---|
| `rest_new.py` | FastAPI + WebSocket `/ws/agent`, autenticazione, avvio dei servizi |
| `alfred_agents/service.py` | Smista i messaggi dell'app, applica i risultati (piani, card, proposte), coda per le app disconnesse |
| `alfred_agents/graph.py` | Grafo: router → esperti in parallelo (`Send`) oppure risposta diretta → fine |
| `alfred_agents/brain.py` | Tutte le chiamate a Groq: router, esperti (`create_agent` + output strutturato), chat, apprendimento, commento del coach |
| `alfred_agents/skills.py` | Registro delle skill: una cartella = un agent; il router legge le `description` |
| `alfred_agents/plans.py` | Schema dei piani compilato dagli agent, modifiche mirate, conversione nel `WeekPlan` dell'app, controlli |
| `alfred_agents/tools.py` | Tool: macro (Mifflin-St Jeor), concierge (ricerca reale + proposta di prenotazione) |
| `alfred_agents/store.py` | SQLite: profilo, piani, eventi (check, pasti, sessioni), dispositivi, abitudini calcolate |
| `model_profiles.py` | Parametri automatici per ogni modello Groq (ragionamento, visione, preview/production) |
| `alfred_google/` | OAuth Google lato server (PKCE, token cifrati), Calendar e Gmail via REST |
| `alfred_agents/assistant_tools.py` | Tool di Agenda, Comunicazioni e Briefing (le modifiche passano dalle conferme) |
| `alfred_agents/actions.py` | Azioni con consenso: proposta → conferma nell'app → esecuzione |
| `alfred_agents/briefing.py` | Dati del briefing e scheduler mattino/sera |
| `alfred_agents/fcm.py`, `weather.py` | Notifiche push (FCM HTTP v1) e meteo (Open-Meteo) |
| `alfred_agents/recipes.py` | Ricette Spoonacular: filtri dal profilo, cache, quota giornaliera |
| `alfred_agents/memory.py` | Qdrant: ricordi con ricerca ibrida densa + BM25, filtri per utente e dominio, dedupe |
| `alfred_food/`, `alfred_training/`, `alfred_concierge/` | Foto del cibo, calorie del coach, concierge (moduli già consegnati, con in più il provider Groq) |
| `skills/` | Le istruzioni degli agent |

## Come funziona un messaggio

1. L'app manda `chat.message`. Il server risponde subito con `chat.ack` (✓✓) e `chat.typing`.
2. **Router**: una sola chiamata veloce, senza ragionamento. Sceglie gli esperti oppure nessuno, e in quel caso risponde Alfred.
3. **Esperti**:
   - lavorano **in parallelo**, ognuno con la propria skill e i propri tool;
   - ricevono la cronologia recente e il contesto del turno: data, profilo, abitudini, ricordi pertinenti e il proprio programma attuale.
4. **Risposte**:
   - un `chat.reply` per esperto, con l'etichetta (Nutrizionista, Personal Trainer…);
   - poi `plan.data` per i programmi nuovi o modificati, `concierge.cards` per le card, `concierge.booking.proposal` per le prenotazioni da confermare.
5. **In background**: l'estrazione della memoria aggiorna il profilo (SQLite) e salva i ricordi (Qdrant).

Chiamate Groq per un "piano completo": 1 router + i 2 esperti in parallelo, con i loro tool. Prima erano circa 10, una dopo l'altra.

## Messaggi gestiti

| Dall'app | Cosa fa il server |
|---|---|
| `chat.message` | Turno di conversazione (sopra). Un messaggio con lo stesso `id` già elaborato riceve solo il `chat.ack` |
| `plan.request` | Rimanda il programma attivo o quello proposto, oppure `plan.empty {domain}` se non c'è. Con `regenerate: true` ne chiede uno nuovo |
| `plan.confirm` | `accepted` → programma attivo, e il vecchio va in archivio. Rifiuto → l'esperto chiede cosa cambiare |
| `plan.progress`, `meal.log` | Salvati come eventi: diventano le abitudini che gli agent vedono |
| `workout.session` | kcal dal Compendium 2024, più il commento breve del trainer → `workout.result` |
| `food.analyze` | Foto → `food.result` (Groq vision + USDA) |
| `concierge.request` / `.book` / `.book.confirm` / `.book.cancel` | Modulo concierge con il consenso obbligatorio |
| `device.register` | Token FCM salvato per le notifiche future |
| `action.confirm` / `action.cancel` | Esegue o annulla una proposta (evento, email) → `action.result` |
| `google.connect` / `google.disconnect` / `google.status.request` | URL di consenso (`google.auth_url`), scollegamento, stato (`google.status`, inviato anche a ogni connessione) |
| `device.location` | Ultima posizione del telefono (arrotondata a ~100 m): contesto "Posizione attuale" per gli agent e ricerca del concierge attorno a te. `concierge.request` accetta anche `lat`/`lng` |
| `pantry.request` / `pantry.update` | Dispensa della famiglia → `pantry.data`. `{op: add\|set_expiry\|set_qty\|consume\|remove}`: senza data, la scadenza è stimata dal tipo di alimento (`estimated: true`). Le modifiche arrivano a tutta la famiglia |
| `product.lookup` | Codice a barre → `product.data`: Open Food Facts (gratuito, senza chiave, dati ODbL), in cache 30 giorni. I nomi dati dalla famiglia ai prodotti sconosciuti vengono ricordati |
| `study.request` / `study.update` | Sezione Studio: percorsi con tappe, schede da ripassare oggi → `study.data`. `{op: review (cardId, correct, finished) \| topic (pathId, idx, status) \| archive (pathId)}` |
| `exercise.request` | Spiegazione di un esercizio del programma (adattata a infortuni, livello e attrezzi) → `exercise.data`, in cache 30 giorni |
| `recipe.request` | Ricetta di un pasto del programma (stesse grammature, profilo rispettato) → `recipe.data`, in cache 30 giorni |
| `briefing.config` | Orari del briefing: `{morning:{enabled,time}, evening:{enabled,time}}` |
| `trip.request` | Viaggi in programma della famiglia → `trip.data {trips[…con items e checklist]}` |
| `trip.update` | `{op: check\|uncheck\|add_check\|remove_check\|remove_item\|cancel_trip, tripId, id?, text?, category?}` → la lista aggiornata a tutta la famiglia |
| `shopping.request` | Lista della spesa della famiglia → `shopping.data {items[{id,name,qty,unit,label,category,checked,source}]}` |
| `shopping.update` | `{op: add\|check\|uncheck\|remove\|clear_checked\|from_plan\|done, id?, name?, qty?, unit?, days?}`: la nuova lista arriva a **tutti i telefoni della famiglia** |

**Modifiche ai programmi.**
- L'esperto restituisce solo i giorni cambiati, e il server li sostituisce mantenendo lo **stesso id**.
- Se il programma era attivo, l'app aggiorna i contenuti e riprogramma i promemoria senza chiedere di nuovo la conferma.
- Un programma nuovo arriva come `proposed` e l'app chiede "Avvia programma?".

**Data di inizio.** Un programma nuovo parte di norma **domani** (`startDate` nel `WeekPlan`). Parte oggi solo se lo chiedi e la prima attività di oggi non è ancora passata. Alla conferma il server ricontrolla e, se serve, sposta la data in avanti. Il Personal Trainer chiede giorni e orario di allenamento se non li conosce: non li dà mai per scontati.

**Controlli automatici sui piani alimentari.** Il server controlla che:
- ci siano i 7 giorni;
- ogni pasto abbia orario e kcal;
- la somma delle kcal del giorno stia entro ±10% del target.

Se qualcosa non torna, l'esperto riceve una sola richiesta di correzione.

## Aggiungere un agent

1. Crea `skills/<nome>/SKILL.md` con il frontmatter:
   - `name`
   - `label`, il nome mostrato in chat
   - `description`, cioè **quando** usarlo: è ciò che legge il router
   - `domain`, opzionale
2. Se l'agent ha bisogno di tool, aggiungili in `build_tools()` (`alfred_agents/tools.py`). Senza tool risponde solo con testo.
3. Riavvia. Il router lo vede da solo.

Le `references/*.md` piccole (in totale sotto 6000 caratteri) vengono incluse nel prompt. Quelle grandi restano disponibili su richiesta, con il tool `read_reference`.

## Cosa è cambiato rispetto a `main_groq_memory.py`

**Protocollo e sicurezza**
- **Protocollo dell'app**: busta `{type,id,ts,payload}` e tutti i tipi dell'app, al posto di `user_message`/`partial`/`final`.
- **Autenticazione**: l'utente si ricava dal token Bearer (`4401` se non è valido), non da `familyId`/`memberId` mandati dal client. Nel `.env` si salva solo l'hash del token.

**Piani**
- **Piani strutturati**: voci con orario, kcal e macro, oppure serie, ripetizioni, recupero e codice per il coach. Nutrizione e allenamento sono separati, come li gestisce l'app.
- **Saluti e chiacchiere**: rispondono senza generare piani.

**Modello**
- **Niente `<think>` in chat**: `reasoning_format="parsed"` per gli esperti, `reasoning_effort="none"` e `temperature=0` per le decisioni.
- **Router unico e parallelo**: niente più cicli supervisor ↔ worker, né `recursion_limit` a 25.
- **Cronologia pulita e limitata**: salva solo i messaggi dell'utente e le risposte finali, non il JSON dei piani, fino a `HISTORY_KEPT` messaggi. Gli esperti ricevono gli ultimi `HISTORY_FOR_AGENTS` messaggi.
- **Cache dei prompt di Groq**: la skill è statica e sta in testa, la cronologia cresce in coda e il contesto variabile sta solo nell'ultimo messaggio.

**Server**
- **Async ovunque**: `AsyncSqliteSaver` al posto del thread con la coda; ogni messaggio è un task, con un lock per utente; niente `reload=True`; i log non contengono il testo dei messaggi.

**Tool**
- **Macro**: Mifflin-St Jeor con attività, soglie minime prudenti e i dati presi dal profilo.
- **Concierge**: card vere (Google Places, Ticketmaster, Tavily) e prenotazione solo come proposta da confermare nell'app.
- Rimosso `generate_exercise_routine`, che restituiva sempre lo stesso testo.

**Skill**
- Riscritte. Le `description` ora servono al router.
- Linee guida incluse nel prompt.
- Tolti i residui `[cite: …]` e i file `.md` di riserva, che erano diversi dagli `SKILL.md`.

## Da sapere

- **Dati sanitari**: profilo, allergie, peso e ricordi sono dati sulla salute. Prima di dare l'app ad altri serve il loro consenso esplicito.
  - `Store.forget_user()` e `Memory.forget()` cancellano tutto ciò che riguarda un utente.
  - `MEMORY_LEARNING=false` spegne l'apprendimento.
- **Modelli**: il router e gli esperti accettano qualunque modello Groq con tool calling. Se cambi modello, controlla nella documentazione di Groq quali valori di `reasoning_effort` accetta.
- **Notifiche push**: i token FCM vengono salvati, ma l'invio dal server non è ancora implementato. I promemoria dei piani li programma il telefono.
