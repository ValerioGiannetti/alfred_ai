# Alfred — App Android

App Android nativa (Kotlin + Jetpack Compose, Material 3) che si collega via **WSS** al server Python degli agent AI.

- UI bianca/arancione, **sidebar** con: Chat · Nutrizionista · Personal Trainer · Concierge · Impostazioni
- **Chat stile WhatsApp**: bolle con codina, orari, spunte (⏱ in coda → ✓ inviato → ✓✓ consegnato), separatori "Oggi/Ieri", "sta scrivendo…", nome dell'agent che risponde
- **Nutrizionista / Personal Trainer**: selettore Lun→Dom (swipe tra i giorni), timeline del giorno con orario, titolo, dettaglio e badge (kcal, serie×ripetizioni…). Quando l'agent manda un programma l'app **chiede conferma**; se premi *Avvia programma* parte e **programma i promemoria** settimanali
- **Check e grafici**: ogni pasto ed esercizio si spunta (anche da "✓ Fatto" nella notifica); la scheda *Andamento* mostra aderenza della settimana, serie di giorni, calorie consumate rispetto all'obiettivo ed esercizi per giorno, con il trend delle ultime 8 settimane
- **Coach di allenamento**: appoggi il telefono e la fotocamera conta le ripetizioni, controlla la postura e ti corregge a voce, gestisce serie e recuperi (MediaPipe Pose, tutto sul telefono); le calorie bruciate le calcola il server con il Compendium 2024
- **Scanner del cibo**: fotocamera live che riconosce il piatto sul telefono mentre inquadri (ML Kit + modello AIY food) e scatta da sola quando è sicura; l'agent nutrizionista stima porzioni, calorie e macro
- **Concierge**: card di tipo **hotel, ristorante, evento, esperienza** in **qualunque città** (predefinita Roma) con ricerca libera, dati e azioni specifiche (Prenota, Chiama, Mappa, Chiedi ad Alfred), filtri per tipo, pull-to-refresh. **Prenota** prepara una proposta che si esegue solo dopo la tua conferma esplicita
- **Agenda e Comunicazioni** (Google Calendar e Gmail): in chat o a voce chiedi impegni, fasce libere, nuovi appuntamenti, riepilogo della posta o risposte. Ogni evento o email da inviare compare in un dialog e parte solo con **Conferma**. Il collegamento a Google si fa in Impostazioni → Account Google
- **Briefing** al mattino e alla sera (orari a scelta): meteo, impegni, email da gestire, programma del giorno e andamento, con notifica
- **Blocco dell'app** con **PIN** e **sblocco biometrico** (impronta o volto, legato al chip di sicurezza), blocco automatico quando esci dall'app, tentativi limitati
- **Firebase Cloud Messaging**: nuovi programmi e messaggi dal server anche ad app chiusa
- **Wake word "Alfred"** sempre attiva (disattivabile), offline, con **Vosk**: quando lo chiami risponde **"Ciao <nome>, come posso aiutarti?"**, poi trascrive il comando, lo invia al server e legge la risposta con la **voce che scegli** nelle Impostazioni

## Avvio rapido

1. Apri la cartella in **Android Studio** (Ladybug o successivo, JDK 17). Al primo sync scarica Gradle 8.9 e le dipendenze.
   Se manca `gradlew`: `gradle wrapper --gradle-version 8.9` dalla root.
2. Scarica i modelli vocali (non inclusi nello zip, ~100 MB in tutto):
   ```bash
   ./scripts/download_vosk_model.sh        # model-it + model-en + model-spk
   ./scripts/download_food_model.sh        # scanner cibo: food_v1.tflite (~2000 piatti)
   ./scripts/download_pose_model.sh        # coach allenamento: pose_landmarker_full.task
   ```
   Su **Windows** (PowerShell) c'è un unico script che li scarica tutti:
   `powershell -ExecutionPolicy Bypass -File scripts\download_models.ps1`
   I modelli finiscono in `app/src/main/assets/` e Android Studio li mette nell'APK al build successivo (circa 110 MB in più).
3. *(Push)* Crea un progetto su console.firebase.google.com → aggiungi un'app Android con package `com.alfred.app` → scarica **`google-services.json`** e mettilo in `app/`. Senza il file l'app compila e funziona lo stesso, solo senza push.
4. Avvia l'app → **Impostazioni** → URL `wss://…` del server + token → *Salva e connetti*.
5. **Impostazioni → La mia voce → Registra la mia voce** (circa un minuto e mezzo): leggi 5 frasi lunghe, di' 3 comandi brevi, poi ripeti "Alfred" 5 volte. Alla fine la verifica "Rispondi solo alla mia voce" si attiva da sola, con soglie tarate su di te. Poi **Prova il riconoscimento** per controllarla.
6. Attiva **Ascolto sempre attivo** (chiede microfono e notifiche) e di' **"Alfred"** → beep → parla.
   In chat il tasto 🎤 (con campo vuoto) fa *push-to-talk* senza wake word.

Emulatore + server sul PC in sviluppo: `ws://10.0.2.2:PORTA/ws` (in chiaro consentito solo per 10.0.2.2/localhost, vedi `res/xml/network_security_config.xml`).

## Struttura

```
app/src/main/java/com/alfred/app/
├── AlfredApp.kt               # Application + AppContainer (DI manuale)
├── MainActivity.kt
├── data/
│   ├── SettingsRepository.kt  # DataStore: URL, token, voce, promemoria
│   ├── PlanStore.kt           # piani attivi/proposti/rifiutati persistiti + token FCM
│   └── AlfredRepository.kt    # stato condiviso: chat, piani (proposta→conferma), card
│   ├── Progress.kt            # DayRecord, MealLog, statistiche per i grafici
│   └── ProgressRepository.kt  # check, pasti registrati, invio plan.progress / meal.log
├── training/
│   ├── Exercises.kt           # catalogo esercizi: angoli, soglie, errori, riconoscimento dal titolo
│   ├── RepCounter.kt          # macchina a stati: ripetizioni, parziali, errori, tempo di tenuta
│   └── PoseTracker.kt         # MediaPipe Pose Landmarker (LIVE_STREAM)
├── reminders/
│   ├── ReminderScheduler.kt   # AlarmManager: un allarme settimanale per voce con orario
│   ├── ReminderReceiver.kt    # mostra la notifica e riprogramma la settimana dopo
│   ├── ReminderActionReceiver.kt # "✓ Fatto" dalla notifica
│   └── BootReceiver.kt        # riprogramma dopo riavvio / cambio ora
├── push/
│   ├── AlfredMessagingService.kt # FCM: plan.proposal, reminder, concierge, chat
│   └── PushManager.kt         # token FCM (Firebase opzionale)
├── net/
│   ├── Protocol.kt            # Envelope + payload (kotlinx.serialization)
│   └── AlfredSocket.kt        # OkHttp WebSocket, backoff, coda offline
├── voice/
│   ├── AlfredListenerService.kt  # FGS microfono: WAKE → COMMAND → WAKE
│   ├── VoskModelHolder.kt     # modelli it (comandi) + en (wake word) + spk (voce)
│   ├── SpeakerVerifier.kt     # x-vector, coseno, impronta vocale
│   ├── AlfredTts.kt, Notifications.kt, ListenerController.kt, ListenState.kt
└── ui/
    ├── AlfredRoot.kt          # drawer, top bar, navigazione, permessi
    ├── MainViewModel.kt
    ├── components/            # BubbleShape, Avatar, Charts (barre/linea/anello), PlanProposalDialog
    ├── training/              # WorkoutCoach: fotocamera, scheletro, contatore, recupero, riepilogo
    ├── food/                  # FoodScanner (CameraX + ML Kit live), FoodLabeler, FoodResultSheet
    ├── screens/ ChatScreen, PlanScreen, ConciergeScreen, SettingsScreen
    └── theme/Theme.kt
```

## Protocollo WebSocket (da allineare al tuo server)

Handshake: header `Authorization: Bearer <token>` (se impostato). Chiusura con codice **4401** = token non valido (l'app non ritenta).

Ogni frame è JSON:
```json
{ "type": "chat.message", "id": "uuid", "ts": 1732700000000, "payload": { } }
```

### Client → Server
| type | payload | note |
|---|---|---|
| `chat.message` | `{"text":"…","source":"text"\|"voice"}` | `id` dell'envelope = id del messaggio |
| `plan.request` | `{"domain":"nutrition"\|"training","regenerate":false}` | inviato alla connessione se non c'è un piano |
| `plan.confirm` | vedi sotto | l'utente ha premuto *Avvia programma* o *Rifiuta* |
| `concierge.request` | `{"type":null\|"hotel"\|"restaurant"\|"event"\|"experience"}` | inviato anche alla connessione |
| `device.register` | `{"fcmToken":"…","platform":"android","appVersion":"1.0.0","timezone":"Europe/Rome"}` | a ogni connessione e quando il token cambia |
| `pong` | `{}` | risposta a `ping` |
| `shopping.request` | `{}` | alla connessione e quando apri *Spesa* |
| `trip.request` | `{}` | alla connessione e quando apri *Viaggi* |
| `trip.update` | `{"op":"check"\|"uncheck"\|"add_check"\|"remove_check"\|"remove_item"\|"cancel_trip","tripId":1,"id":…,"text":"…"}` | |
| `shopping.update` | `{"op":"add"\|"check"\|"uncheck"\|"remove"\|"clear_checked"\|"from_plan","id":…,"name":"…","days":7}` | |

### Server → Client
| type | payload |
|---|---|
| `chat.ack` | `{"id":"<id messaggio>"}` → ✓✓ |
| `chat.typing` | `{"typing":true,"agent":"nutrizionista"}` |
| `chat.reply` | `{"text":"…","agent":"personal trainer","replyTo":"<id messaggio>"}` |
| `plan.data` | vedi sotto |
| `concierge.cards` | `{"cards":[ConciergeCard…]}` (vedi sotto) |
| `error` | `{"message":"…","code":"…","domain":"nutrition"}` |
| `trip.data` | `{"trips":[{"id":1,"title":"…","destination":"…","start_date":"2026-12-05","end_date":"…","nights":2,"items":[…],"checklist":[…]}]}` — a tutti i telefoni della famiglia |
| `shopping.data` | `{"items":[{"id":1,"name":"Latte","qty":1000,"unit":"ml","label":"1 l","category":"Latticini e alternative","checked":false,"source":"piano"}]}` — a tutti i telefoni della famiglia |
| `ping` | `{}` |

### Programmi: proposta → conferma → promemoria

`plan.data` (server → client):
```json
{
  "domain": "training",
  "id": "plan-2026-48-training",
  "status": "proposed",
  "title": "Ricomposizione corporea – settimana 1",
  "generatedAt": 1732700000000,
  "notes": "3 allenamenti forza + 2 cardio",
  "days": [
    { "day": "MON", "title": "Upper body", "summary": "Focus spinta",
      "items": [ { "time": "07:00", "title": "Panca piana", "detail": "Recupero 90s", "tag": "4x8" } ] }
  ]
}
```
- `id`: identifica il programma. Se manca, l'app ne calcola uno dal contenuto.
- `status`: `"proposed"` (default) apre la richiesta di conferma; `"active"` lo attiva subito, senza chiedere (per esempio se è già stato confermato da un altro dispositivo).
- Se arriva lo stesso `id` del piano già attivo, l'app aggiorna solo i contenuti e non chiede nulla. Un `id` già rifiutato non viene riproposto.
- `day` accetta `MON..SUN`, `monday`, `lun`, `lunedì` o `1..7`. Ogni voce con `time` `"HH:mm"` diventa un **promemoria settimanale**; `"notify": false` la esclude.

Conferma (client → server), `plan.confirm`:
```json
{
  "domain": "training", "planId": "plan-2026-48-training", "accepted": true,
  "localReminders": true, "leadMinutes": 10, "timezone": "Europe/Rome",
  "reminders": [ { "key": "training-1-0-07:00", "domain": "training", "weekday": 1,
                   "time": "07:00", "title": "Panca piana", "body": "Recupero 90s · 4x8" } ]
}
```
Con `accepted: false` l'utente ha rifiutato: l'agent può elaborare un'alternativa e mandarla con un nuovo `id`.

**Chi manda le notifiche?** I promemoria li programma **il telefono** (AlarmManager), quindi arrivano anche offline e senza duplicati. `localReminders: true` dice al server di **non** rimandarli via FCM. Firebase serve per tutto ciò che nasce sul server mentre l'app è chiusa.

### Nessun programma
Se per un dominio non c'è un programma, il server risponde `plan.empty {domain}` e la schermata smette di caricare. Il pulsante "Chiedi al nutrizionista" o "Chiedi al personal trainer" avvia la richiesta (`plan.request` con `regenerate: true`). Una proposta non confermata si vede in **anteprima**, con la fascia arancione "da confermare": non ha promemoria né spunte finché non premi "Avvia programma".

### Data di inizio del programma
- `WeekPlan.startDate` (yyyy-MM-dd) la decide il server. Di norma è **domani**. È oggi solo se lo chiedi e la prima attività di oggi non è ancora passata.
- Se confermi più tardi del previsto, il server sposta la data in avanti e rimanda il programma con il nuovo `startDate`.
- Prima di quella data l'app non programma promemoria, non permette spunte né il coach, e l'andamento non conta quei giorni. Il dialog di conferma e la schermata del programma mostrano "Inizia domani, martedì 1 dicembre".

### Ricette dei pasti
- Sotto ogni pasto della Nutrizionista c'è il tasto **Ricetta**. Apre un foglio con ingredienti, passaggi numerati, tempo e consigli.
- La ricetta usa **gli stessi ingredienti e le stesse grammature del piano** e rispetta allergie e regime.
- Protocollo: `recipe.request {title, detail, kcal}` → `recipe.data {requestId, title, servings, minutes, ingredients[{name, quantity}], steps[], tips[]}`.
- Il server la tiene in cache per 30 giorni; l'app la ricorda finché resta aperta.

### Spiegazione degli esercizi
- Su ogni esercizio del programma di allenamento c'è **Come si fa?**. La spiegazione comprende muscoli, attrezzi, posizione di partenza, esecuzione passo per passo, respirazione, errori da evitare, varianti più facile e più difficile, e le avvertenze legate agli infortuni del profilo.
- Messaggi: `exercise.request {title, detail}` → `exercise.data`. Il server tiene la spiegazione in cache per 30 giorni, per utente.

### Cosa cucino? (Cuoco)
- Nella schermata **Spesa**, il chip **Cosa cucino?** chiede al Cuoco ricette con quello che c'è in dispensa, a partire dagli alimenti in scadenza. Lo puoi chiedere anche in chat o a voce.
- Con un **programma alimentare attivo** il chip non compare. Se lo chiedi lo stesso, il Cuoco non propone ricette libere: ti ricorda il prossimo pasto del piano e cosa manca in dispensa.

### Fotocamera sempre disponibile
- **Nutrizionista → "Scansiona pasto"**: nella scheda Programma, anche senza un programma attivo (in quel caso serve solo a contare le calorie).
- **Personal Trainer → "Coach"**: sessione libera. Scegli uno degli 8 esercizi riconosciuti; vengono proposte 3 serie da 10, oppure 3×30 s per il plank. Le sessioni libere vanno nell'andamento ma non spuntano voci del programma. Gli esercizi del programma di oggi hanno anche il loro tasto "Allenati con il coach".

### Check e andamento
Ogni spunta manda `plan.progress` (client → server):
```json
{ "domain": "nutrition", "planId": "plan-…", "date": "2026-11-27", "itemIndex": 2,
  "title": "Pranzo", "done": true, "doneCount": 3, "total": 5, "ts": 1732700000000 }
```
`itemIndex` è la posizione della voce in `days[].items` di quel giorno. Lo storico per i grafici resta sul telefono (180 giorni). Ogni giorno salva il piano com'era quel giorno, così i grafici restano corretti anche quando il programma cambia. Gli agent ricevono i check e possono adattare il programma successivo.

Per le calorie: `PlanItem.kcal` (oppure un `tag` tipo `"520 kcal"`) è l'obiettivo del pasto. Le calorie consumate in un giorno sono i pasti scansionati più i pasti del piano spuntati senza foto, contati con le kcal previste.

### Scanner del cibo
1. **Sul telefono, in tempo reale**: CameraX → un frame ogni ~300 ms → ML Kit con `food_v1.tflite` (Google AIY, ~2000 piatti; etichette in inglese). Senza il modello usa il labeler base, che riconosce solo categorie generiche ("Food", "Pizza", "Bread"…). Quando lo stesso piatto resta riconosciuto per 4 analisi con confidenza ≥ 55%, il mirino diventa arancione e dopo 1,2 s scatta da solo (si può disattivare). C'è anche il pulsante di scatto, il flash e la galleria.
2. **Sul server**: la foto (JPEG, lato lungo ≤ 1024 px, < 400 KB) e le etichette vanno all'agent con `food.analyze`:
```json
{ "image": "<base64>", "mime": "image/jpeg",
  "mealHint": "07:30 Colazione Yogurt greco e frutti rossi; 13:00 Pranzo …",
  "detected": [ { "name": "Spaghetti carbonara", "confidence": 0.82 } ], "locale": "it-IT" }
```
L'id dell'envelope è il `requestId`. Risposta `food.result`:
```json
{ "requestId": "<id envelope>", "totalKcal": 640, "notes": "Porzione stimata media",
  "items": [ { "name": "Spaghetti alla carbonara", "grams": 220, "kcal": 590,
               "protein": 22, "carbs": 68, "fat": 24, "confidence": 0.8 },
             { "name": "Pane", "grams": 20, "kcal": 50 } ] }
```
In caso di errore: `error` con `"domain": "food"`. Timeout lato app: 60 s.
3. **Registrazione**: l'utente può escludere alimenti, sceglie a quale pasto di oggi corrisponde (proposto quello più vicino all'ora attuale) o "Extra", e salva. Il pasto collegato viene spuntato e il server riceve `meal.log` con kcal, macro e alimenti.

> **Attenzione al server**: la libreria Python `websockets` accetta di default messaggi fino a **1 MB** (`max_size`). La foto resta sotto i 400 KB, ma se cambi la qualità alza `max_size` in `websockets.serve(...)`.

Lato agent serve un modello vision (per esempio GPT-4o, Claude o Gemini) con un prompt che restituisca il JSON qui sopra. Le etichette `detected` e `mealHint` aiutano molto a stimare correttamente porzioni e piatto.

### Coach di allenamento (fotocamera)
Su ogni esercizio di **oggi** riconosciuto compare il pulsante **Allenati con il coach**:
1. Appoggi il telefono (fotocamera frontale di default, si può cambiare). Il coach parte quando ti vede per intero per 1,5 s.
2. **MediaPipe Pose Landmarker** (33 punti del corpo, sul telefono, nessun video inviato) → angoli articolari in coordinate 3D → macchina a stati con isteresi: riposo → picco → riposo = 1 ripetizione. I movimenti a metà sono contati come *parziali*, con un suggerimento. Durante il movimento si controllano gli errori di postura (devono persistere qualche frame, per non scattare col rumore).
3. Alfred conta a voce ("uno, due…"), corregge ("Tieni il petto alto") al massimo ogni 3,5 s, gestisce il recupero con il conto alla rovescia e passa alla serie successiva.
4. Alla fine: riepilogo per serie e postura → **Salva**. L'esercizio si spunta se hai fatto almeno l'80% dell'obiettivo; il server riceve `workout.session` e risponde `workout.result` con kcal e commento, mostrati in un popup e nella scheda Andamento.

| Esercizio | Angolo misurato | Riposo → picco | Errori controllati | Inquadratura |
|---|---|---|---|---|
| Squat | anca-ginocchio-caviglia | 160° → 100° | busto troppo inclinato (>55°) | di lato |
| Piegamenti | spalla-gomito-polso | 155° → 95° | bacino fuori linea | di lato, a terra |
| Curl bicipiti | spalla-gomito-polso | 150° → 55° | gomito che si sposta (>35°) | di lato |
| Affondi | anca-ginocchio-caviglia | 160° → 105° | busto inclinato (>30°) | di lato |
| Lento avanti | gomiti (media dei due) | 95° → 160° | – | di fronte |
| Alzate laterali | anca-spalla-gomito | 30° → 75° | oltre le spalle (>110°) | di fronte |
| Stacco | spalla-anca-ginocchio | 165° → 110° | – | di lato |
| Plank | spalla-anca-caviglia (tempo) | tenuta | bacino fuori linea (<160°) | di lato, a terra |

L'esercizio si riconosce dal campo `exercise` del `PlanItem` (`squat`, `push_up`, `bicep_curl`, `lunge`, `shoulder_press`, `lateral_raise`, `deadlift`, `plank`) oppure da parole del titolo ("squat", "piegamenti", "affondi", "stacco", "plank"…). Serie e ripetizioni vengono da `sets`/`reps`/`holdSec`/`restSec` oppure da un tag tipo `"4x10"` o `"3x30s"`. Le soglie sono in `training/Exercises.kt`: sono valori di partenza, da tarare provando sui tuoi esercizi.

Limiti: serve il corpo intero inquadrato e dall'angolo giusto. Esercizi molto coperti (panca piana) o lentissimi sono meno affidabili, e le correzioni sono indicazioni da allenamento, non valutazioni mediche.

### Push Firebase (FCM)
Il server usa il token ricevuto con `device.register` (Admin SDK Python: `firebase_admin.messaging`). Messaggi **data**, campo `type`:

| type | data | effetto |
|---|---|---|
| `plan.proposal` | `domain`, `title?`, `plan?` (WeekPlan in JSON) | notifica "nuovo programma"; con `plan` viene salvato subito come proposta |
| `reminder` | `title`, `body?`, `domain?` | notifica promemoria inviata dal server |
| `concierge` | `title?`, `body?` | notifica + aggiornamento delle card |
| `chat` | `title?`, `body` | messaggio di un agent |

Esempio lato server:
```python
from firebase_admin import messaging
messaging.send(messaging.Message(
    token=fcm_token,
    data={"type": "plan.proposal", "domain": "nutrition", "title": "Piano proteico – settimana 2"},
    android=messaging.AndroidConfig(priority="high"),
))
```

### Agenda, Comunicazioni e Briefing

| Direzione | type | payload |
|---|---|---|
| server → client | `action.proposal` | `{proposalId, kind: "calendar.create"\|"calendar.update"\|"calendar.delete"\|"email.send", title, summary, details[], agent, expiresAt}` |
| client → server | `action.confirm` | `{proposalId, consent: true}`: lo manda solo il pulsante del dialog |
| client → server | `action.cancel` | `{proposalId}` |
| server → client | `action.result` | `{proposalId, status: "done"\|"failed"\|"cancelled", message, url?}` |
| client → server | `google.connect` / `google.disconnect` / `google.status.request` | `{}` |
| server → client | `google.auth_url` | `{url}`: l'app lo apre nel browser |
| server → client | `google.status` | `{configured, connected, email?, calendar, gmail}`, inviato anche a ogni connessione |
| client → server | `briefing.config` | `{morning:{enabled,time}, evening:{enabled,time}}`, inviato a ogni connessione e a ogni modifica |

- **Proposte:** il dialog di conferma compare in qualunque schermata, anche se la richiesta è partita a voce. Se l'app è in background arriva una notifica.
- **Email:** il server la salva subito come bozza in Gmail. "Non inviare" la lascia tra le bozze.
- **Google:** il refresh token di Google non arriva mai al telefono, resta cifrato sul server.
- **Briefing:** arriva come normale `chat.reply` (agente "Briefing") più una push `chat`.

### Spesa (condivisa in famiglia)
- Voce **Spesa** nel menu laterale: lista divisa per reparto, spunta con un tocco, ✕ per togliere, *Rimuovi spuntati*.
- **Dal piano alimentare** (3, 7 o 14 giorni): il server somma gli ingredienti dei pasti del programma attivo e toglie quello che c'è già in dispensa.
- La lista è della **famiglia** (stesso `familyId` del token): se tua moglie aggiunge il latte, lo vedi subito. Funziona anche a voce o in chat ("aggiungi uova e pane alla spesa").
- Scadenze di casa e finanze si usano dalla chat; compaiono anche nel briefing del mattino.

### Dispensa: scanner e scadenze
- **Spesa → Dispensa**. Nella lista, spunta quello che hai preso e tocca **Ho fatto la spesa**: gli articoli passano in dispensa con una scadenza **stimata** dal tipo di alimento (≈, da verificare).
- **Scansiona** (codice a barre, ML Kit sul telefono): il server cerca il prodotto su Open Food Facts e ne ricava nome, formato, reparto e la stima della scadenza.
  - Se il prodotto non c'è, gli dai un nome una volta: per la tua famiglia lo ricorda.
  - I codici 2D GS1 (DataMatrix o QR "Digital Link") possono contenere la scadenza: se ci sono, viene letta direttamente.
- **Leggi la data**: inquadri "da consumarsi entro…" o "TMC…". Il testo viene letto sul telefono (ML Kit, nessuna foto inviata) e la data è accettata quando compare uguale in due fotogrammi. Riconosce `12/12/2026`, `15.12.26`, `15 DIC 26`, `03/2027` (fine mese) ed `entro il 3/12`. Tra più date preferisce quella vicina a "scad./entro/TMC/EXP", che non sia già passata (le altre sono di solito date di produzione).
- Tocca un alimento per correggere la data o segnarlo **usato / finito**. Il riquadro ⏰ "da usare presto" chiede al Cuoco come usarli. Gli alimenti in scadenza entro 2 giorni compaiono anche nel briefing del mattino.
- Messaggi: `pantry.request` → `pantry.data`; `pantry.update {op: add|set_expiry|set_qty|consume|remove}`; `product.lookup {barcode}` → `product.data`; `shopping.update {op:"done"}`.

### "Hai mangiato?"
- Un'ora dopo ogni pasto del piano **non ancora segnato** (e senza foto del cibo nelle 2 ore prima) arriva una notifica con tre pulsanti:
  - **✓ Sì, come da piano**: lo segna;
  - **📷 Altro**: apre lo scanner del cibo per fotografare cosa hai mangiato davvero;
  - **Salta**: chiude la notifica.
- È locale, come i promemoria: funziona offline e senza Firebase. Si spegne in Impostazioni, sotto **Chiedimi se ho mangiato**.

### Viaggi (condivisi in famiglia)
- I viaggi si creano parlando con Alfred: "organizziamo un weekend in Val d'Orcia dal 5 al 7 dicembre".
- Voce **Viaggi** nel menu: card con conto alla rovescia e avanzamento della valigia. Toccando una card si apre il dettaglio:
  - **Itinerario**: giorno per giorno, compresi i giorni liberi;
  - **Valigia**: documenti, cose da fare prima di partire, bagaglio e bagaglio a mano, da spuntare e con aggiunta libera.
- Le tappe possono avere un link (**Apri per prenotare ↗**): per esempio il volo trovato da Alfred su Google Flights.
- Il briefing ricorda la partenza, le cose ancora da fare, il meteo a destinazione nei 2 giorni prima e i documenti in scadenza.

### Studio (Tutor)
- Voce **Studio** nel menu: i percorsi creati dal Tutor, con avanzamento delle tappe, schede imparate e data del prossimo ripasso. Tocca una tappa per segnarla come fatta, in corso o da fare.
- **Ripasso di oggi** → schede a tutto schermo: leggi la domanda, **Mostra la risposta**, poi **La sapevo** o **Non la sapevo**. Le giuste tornano più avanti (2, 4, 8, 16 giorni), le sbagliate domani. Alla fine vedi il punteggio.
- **Nuovo percorso**, **Chiedi al Tutor** e **Nuove schede** aprono la chat con la richiesta già scritta. Puoi archiviare un percorso concluso.

### Posizione
- Al primo avvio l'app chiede il permesso della posizione approssimativa. Poi la manda al server a ogni connessione e quando torni nell'app (al massimo una volta ogni 10 minuti), arrotondata a circa 100 m.
- Serve per il **meteo del briefing**, che è quello di dove sei e non di una città cercata, e per il concierge "qui vicino".
- Scegliere una città nel concierge vale solo per le ricerche del concierge e non cambia la posizione del briefing. Si spegne in Impostazioni → Briefing → **Usa la mia posizione**.

### Eliminare un programma
- Nel programma, menu **⋮ → Elimina programma**, con conferma. In alternativa scrivi in chat "elimina il piano di allenamento" o "elimina la dieta": Alfred mostra la conferma nell'app.
- Spariscono il programma attivo, l'eventuale proposta e i promemoria, sul telefono e sul server (`plan.delete` → `plan.deleted`). Lo storico dei progressi resta.

### Programmi che iniziano più avanti
- Se un programma parte la settimana prossima, la schermata mostra **quella settimana**, con l'indicazione "Settimana dal …". I giorni prima dell'inizio dicono "Il programma inizia …": niente spunte né promemoria fino ad allora.

### Concierge: dove ti trovi
- Alla prima apertura del Concierge l'app chiede la **posizione approssimativa** (`ACCESS_COARSE_LOCATION`, precisione di quartiere). Con il permesso la barra mostra 📍 *Città · qui* e la ricerca parte da dove sei (`concierge.request` con `lat`/`lng`).
- **"Cambia"** apre la scelta: *Usa la mia posizione*, oppure una città o una zona scritta a mano (per esempio "Val d'Orcia"). La scelta manuale vale finché non torni alla posizione.
- L'app invia la posizione anche al server (`device.location {lat, lng, city, ts}`, al massimo ogni 10 minuti) così in chat funzionano "qui" e "vicino a me". Il server conserva solo l'ultima posizione, arrotondata a circa 100 m.
- Senza permesso, o con la posizione spenta, si usa la città salvata.

### Concierge: città, ricerca e prenotazioni
`concierge.request` ora accetta `{"type": null, "city": "Milano", "query": "sushi"}`. La città scelta resta salvata (Impostazioni dell'app, predefinita Roma) e `concierge.cards` può indicare `city` nella risposta.

Prenotazione (dettagli e regole lato server nel README dei moduli server):
1. **Prenota** sulla card → modulo: giorno, ora e persone (ristoranti/esperienze), arrivo-partenza e ospiti (hotel), numero di biglietti (eventi) → `concierge.book`. **Non prenota ancora nulla.**
2. Il server risponde `concierge.booking.proposal`. L'app mostra cosa verrà fatto, il prezzo, la scadenza della proposta e una casella **"Autorizzo Alfred a procedere"**: il pulsante **Conferma prenotazione** si attiva solo dopo averla spuntata.
3. Solo allora parte `concierge.book.confirm {proposalId, consent: true}` → `concierge.booking.result`: `confirmed` (con codice), `pending` (richiesta inviata al locale), `handoff` (si apre la pagina ufficiale) o `failed`.

La stessa finestra di conferma compare anche quando chiedi una prenotazione in chat o a voce ("Alfred, prenotami da Enzo sabato alle 20:30"): il server prepara la proposta, e la conferma resta un tocco nell'app.

### Card concierge
```json
{
  "id": "evt-42", "type": "event", "title": "Jazz sotto le stelle", "category": "Concerto",
  "imageUrl": "https://…", "subtitle": "Quartetto dal vivo", "description": "…",
  "startsAt": 1733000400000, "endsAt": 1733007600000, "venue": "Villa Ada", "address": "Via Salaria 265, Roma",
  "lat": 41.93, "lng": 12.50, "price": "da 25 €", "tags": ["all'aperto"],
  "actionLabel": "Biglietti", "actionUrl": "https://…",
  "attribution": "Fonte: Ticketmaster", "bookable": true
}
```
| campo | hotel | restaurant | event | experience/other |
|---|---|---|---|---|
| `rating` | stelle (1-5) | voto (es. 4.6) | – | voto |
| `price` | "da 120 €/notte" | "€€" | "da 25 €" | libero |
| `cuisine` | – | "Giapponese" | – | – |
| `startsAt`/`endsAt` | – | – | epoch ms | – |
| `venue` | – | – | luogo | – |
Comuni: `address`, `lat`/`lng` (pulsante Mappa), `phone` (Chiama), `actionUrl` + `actionLabel` (pulsante principale; default: Prenota / Prenota un tavolo / Biglietti), `tags`.
*Chiedi ad Alfred* manda in chat un messaggio con `[card:<id>]` in coda, così l'agent concierge sa a quale card ci si riferisce.

## Attivazione: solo "Alfred" e solo la tua voce

### 1. Solo la parola "Alfred"
- La wake word usa il **modello inglese**, che ha "alfred" nel vocabolario (quello italiano small probabilmente no). I comandi restano trascritti col modello **italiano**.
- Grammatica ristretta `["alfred","[unk]"]` e regole rigide in `checkWake()`:
  1. l'enunciato deve essere **esattamente una parola, "alfred"**: niente prima o dopo. "Alfredo", "alfred è uscito" o una parola simile dentro una frase vengono scartati;
  2. confidenza della parola ≥ soglia (default 0,85, regolabile);
  3. durata tra 0,25 e 1,2 s.
- Quindi si dice **"Alfred" → pausa → beep → comando**.

### 2. Solo la tua voce (speaker verification)
- Modello `vosk-model-spk-0.4`: per ogni enunciato Vosk restituisce un **x-vector** (128 valori) che descrive la voce.
- **Registrazione in tre fasi**:
  1. **5 frasi lunghe** (almeno 2,5 s di voce ciascuna) → **impronta principale**, indipendente dal testo. Vosk spezza il risultato a ogni pausa, quindi i segmenti della stessa frase si **sommano** (media pesata per durata) finché non si arriva a 2,5 s: puoi leggere con pause naturali, e una barra mostra i secondi raccolti.
  2. **3 comandi brevi di verifica** ("Che allenamento ho oggi?"…) → servono **solo a tarare la soglia** dei comandi e non entrano nell'impronta.
  3. **5 × "Alfred"** → impronta corta per il primo filtro sull'attivazione.

### Taratura della voce (come si calcolano le soglie)
- **Comandi:** soglia = media − 2 deviazioni standard delle similarità tra i **comandi di verifica** e l'impronta delle frasi. Hanno la stessa durata dei comandi reali e non sono stati usati per costruire l'impronta, quindi la soglia rispecchia l'uso vero.
- **"Alfred":** *leave-one-out*: ogni pronuncia viene confrontata con la media delle **altre** quattro.
- **Perché è cambiata:** prima la soglia veniva calcolata confrontando i campioni con un'impronta che **li conteneva**, e sulle frasi lunghe invece che sui comandi brevi. Le similarità risultavano gonfiate, la soglia troppo alta, e la tua voce veniva respinta quasi sempre: in una simulazione con vettori a 128 dimensioni e rumore realistico, il 100% dei comandi brevi. Con la taratura nuova, nella stessa simulazione, la tua voce è respinta circa l'11% delle volte e una voce diversa è accettata quasi mai. I numeri reali dipendono dal telefono e dall'ambiente: usa **Prova il riconoscimento**.
- **Qualità:** dopo la registrazione l'app dice se è *buona*, *discreta* o *bassa* (similarità dei comandi di verifica). Se è bassa, rifalla in silenzio, a 30-50 cm dal telefono.
- **Nel dubbio si respinge:** se la verifica è attiva ma Vosk non restituisce l'impronta (per esempio `model-spk` mancante), "Alfred" e i comandi vengono rifiutati, non accettati.
- I profili registrati con la versione precedente funzionano ancora, ma conviene **registrare di nuovo** per avere la taratura con i comandi di verifica.

### Prova il riconoscimento
**Impostazioni → La mia voce → Prova il riconoscimento**: parli liberamente per un minuto e vedi, frase per frase, "Sei tu ✓" o "Non riconosciuto" con punteggio e soglia. **Nessun comando viene eseguito.** Fai provare anche un'altra persona:
- se respinge te → abbassa un po' "Severità voce sui comandi";
- se accetta l'altra persona → alzala, o registra di nuovo in un ambiente più silenzioso.

### Saluto e voce di Alfred
- **Impostazioni → Profilo → Nome**: Alfred ti saluta con "Ciao <nome>, come posso aiutarti?" (senza nome: "Ciao, come posso aiutarti?"). Il nome compare anche nella schermata iniziale della chat.
- Il microfono per il comando si apre **solo quando il saluto è finito**, così Alfred non registra la propria voce. I secondi per parlare (8) partono da lì. Se il motore vocale non segnala la fine, il microfono si apre comunque dopo 6 s.
- **Impostazioni → Voce di Alfred**:
  - *Saluto quando lo chiami*: spento = solo un beep, come prima;
  - *Voce*: le voci italiane installate sul telefono (offline o online, alta qualità), ognuna con ▶ per ascoltarla mentre dice il tuo saluto. "Scarica altre voci" apre le impostazioni del motore TTS (con Google Speech Services ce ne sono diverse);
  - *Velocità* e *Tono*.
  La voce scelta vale per il saluto e per le risposte lette ad alta voce. Il tasto 🎤 della chat non saluta: un beep e ascolta subito, per essere più rapido.

### Blocco con PIN e biometria
**Impostazioni → Sicurezza → Blocca Alfred con PIN.**
- **PIN** di 4 o 6 cifre, chiesto due volte. Quelli banali (0000, 1234, 4321…) non sono accettati. È obbligatorio anche con la biometria, perché fa da alternativa.
- **Come è protetto:** il PIN non viene salvato. Si salva HMAC-SHA256(sale + PIN) calcolato con una chiave dell'**Android Keystore**, che non si può estrarre: anche copiando i dati dell'app non si può indovinare il PIN fuori dal telefono. Il confronto è a tempo costante. Se il Keystore manca si ripiega su PBKDF2 con 150.000 iterazioni.
- **Tentativi:** 5 errori, poi 30 s di attesa che raddoppiano a ogni errore successivo (fino a 15 min). Il conteggio resta anche chiudendo l'app.
- **Sblocco biometrico** (Impostazioni → Sicurezza → *Sblocco con impronta o volto*): BiometricPrompt di sistema con "Usa il PIN" come alternativa. Si attiva dopo il PIN e una prima autenticazione riuscita.
  - **Solo impronta (più sicuro, predefinito):** sensori di classe 3 (impronta, volto 3D). All'attivazione Alfred crea nel **Keystore** una chiave AES che si può usare solo subito dopo la biometria (`setUserAuthenticationRequired`, `AUTH_BIOMETRIC_STRONG`). Con quella chiave cifra un segreto casuale. Ogni sblocco deve decifrarlo: non basta che "il sistema dica sì", deve lavorare il chip di sicurezza.
  - **Nuove impronte nel telefono:** la chiave è creata con `setInvalidatedByBiometricEnrollment(true)`. Se qualcuno registra un'impronta o un volto nel telefono, la chiave smette di funzionare, Alfred disattiva la biometria e chiede il PIN e una nuova attivazione.
  - **Anche il volto:** compare solo se il telefono ha lo sblocco con la fotocamera frontale (classe 2). È più comodo ma si può ingannare più facilmente, e Android non permette di legarlo a una chiave crittografica: l'app lo segnala.
  - **PIN almeno ogni 72 ore**, come fa Android: dopo 3 giorni senza PIN la biometria non basta.
  - La richiesta biometrica compare da sola **una volta** per ogni blocco e a ogni ritorno nell'app. Se scegli "Usa il PIN" non si ripresenta, ma resta il pulsante con l'impronta.
  - Se il telefono non ha impronte registrate, l'impostazione apre direttamente la schermata di sistema per aggiungerne una.
  - Errori del sensore (troppi tentativi, sensore bloccato) mostrati sulla schermata di blocco.
- **Blocco automatico:** subito, dopo 1, 5 o 15 minuti fuori dall'app (predefinito 1 min). Con "Subito", anche aprire la galleria o una pagina di prenotazione fa ribloccare l'app al ritorno. C'è anche **Blocca ora**.
- **Nascondi nelle app recenti** (attivo di default): anteprima oscurata e niente screenshot (`FLAG_SECURE`).
- Disattivare il blocco, cambiare il PIN o attivare la biometria richiedono **il PIN**: la biometria qui non basta, così chi riesce ad appoggiare il tuo dito sul telefono non può togliere il blocco.
- **PIN dimenticato:** non si recupera. L'unica strada è cancellare i dati di Alfred su questo telefono (impostazioni, voce registrata, storico); quello che sta sul server resta.
- **Comandi vocali ad app bloccata:** se è attiva "Rispondi solo alla mia voce", Alfred continua a rispondere a te. Altrimenti ignora i comandi e chiede di sbloccare, così chiunque passi vicino al telefono non può usarlo. Le prenotazioni richiedono comunque la conferma nell'app, quindi lo sblocco.
- Limite: l'attesa dopo troppi errori usa l'orologio del telefono, quindi chi cambia la data di sistema può accorciarla. Resta comunque impossibile provare i PIN fuori dal telefono.

### Modalità sempre in ascolto
Si spegne da **Impostazioni → Assistente vocale → Modalità sempre in ascolto**, dall'icona del microfono nella barra in alto o da **Disattiva** nella notifica. Il servizio controlla da solo l'impostazione e si ferma appena la disattivi, anche se l'app non è aperta. Da spenta, il microfono è chiuso: puoi comunque parlare con il tasto 🎤 della chat, che ascolta un solo comando e poi si spegne. La registrazione della voce e la prova funzionano anche con l'ascolto spento.

### Limiti reali
- Su "Alfred" da solo (~0,5 s) l'x-vector resta **rumoroso**: per questo la decisione vera si prende sul comando, con l'impronta delle frasi. Anche così Vosk distingue bene voci diverse, meno bene voci molto simili (per esempio familiari stretti).
- I comandi cortissimi (meno di 1 s, tipo "stop") si basano solo sul controllo di "Alfred".
- **Non è una protezione di sicurezza**: una registrazione della tua voce la supera. Non usarla per azioni sensibili (pagamenti, serrature).
- Rumore, raffreddore o un microfono diverso (cuffie BT) abbassano il punteggio: in quel caso registra di nuovo la voce.

### Se non basta: modelli ML dedicati
Sostituisci un pezzo alla volta, senza toccare il resto dell'app:
1. **Wake word**: modello **openWakeWord** "alfred" addestrato con dati sintetici + campioni tuoi, esportato in TFLite. Consuma meno ed è più preciso della grammatica Vosk.
2. **Voce**: **ECAPA-TDNN** (SpeechBrain, pre-addestrato su VoxCeleb) convertito in TFLite/ONNX. È molto più accurato degli x-vector Vosk su enunciati brevi. In app cambia solo `SpeakerVerifier.extract()`: stesso coseno, stessa registrazione.
3. Alternativa commerciale: Picovoice Porcupine (wake word) + Eagle (riconoscimento del parlante), on-device. Serve un AccessKey e la licenza per l'uso commerciale.

## Note Android
- Il servizio è `foregroundServiceType="microphone"` (obbligatorio da Android 14) con notifica fissa e azione "Disattiva".
- **Non** parte al riavvio del telefono: da Android 15 un FGS microfono non può essere avviato da `BOOT_COMPLETED`. Va riaperta l'app una volta.
- Su alcuni produttori (Xiaomi, Huawei, Samsung…) escludi l'app dall'ottimizzazione batteria (pulsante in Impostazioni) o il servizio può essere ucciso.
- La chat è in memoria: per persisterla aggiungi Room in `AlfredRepository`. Piani e promemoria invece sono persistiti.
- **Sveglie esatte** (Android 12+): senza il permesso, concedibile in Impostazioni → Promemoria, Android può ritardare i promemoria di qualche minuto.
- I promemoria si riprogrammano da soli dopo riavvio, aggiornamento dell'app e cambio di ora o fuso orario.
