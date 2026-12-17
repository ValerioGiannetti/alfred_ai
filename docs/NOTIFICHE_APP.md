# Notifiche delle altre app

## Cosa fa

Con il permesso «Accesso alle notifiche», Alfred legge le notifiche **solo delle app che scegli tu**. Ogni app ha
una categoria:

| Categoria | Cosa ne esce | Cosa fa Alfred |
|---|---|---|
| **Pacchi** (Amazon, corrieri…) | stato: spedito, in transito, in consegna, consegnato, da ritirare, problema | elenco dei pacchi degli ultimi 14 giorni («ho pacchi in arrivo?»); avviso quando è «in consegna oggi», «da ritirare» o c'è un problema; evento delle regole `package.update` |
| **Spese** (banca, carte) | importo ed esercente | elenco e totale («quanto ho speso con la carta questo mese?»), anche per l'esperto Finanze |
| **Messaggi** (WhatsApp, SMS, Telegram…) | mittente e testo, **solo** se il testo contiene un giorno, un'ora o una richiesta | il modello veloce cerca un appuntamento o un promemoria e Alfred lo propone con la card (evento in agenda o sveglia sul telefono) |
| **Ignora** | niente | (di partenza tutte le app sono così) |

## Privacy

- **Si riconosce tutto sul telefono:** al server va solo il risultato. Per i pacchi lo stato e il titolo, per le
  spese importo ed esercente (**mai il saldo, mai il testo**), per i messaggi il testo solo se contiene un impegno.
- **I codici di verifica** (OTP, PIN, «il tuo codice è…») non escono mai dal telefono. Il server ha un secondo
  filtro che li scarta comunque.
- **Il testo dei messaggi non si salva** e non entra nella chat: si usa per una sola estrazione e poi si butta.
  Il messaggio è trattato come un DATO tra delimitatori, mai come istruzioni.
- Al massimo 10 messaggi l'ora vanno al modello, così una chat di gruppo vivace non costa.
- Le azioni che escono da Alfred (evento, sveglia) passano sempre dalla card.

## Il codice

### Android (`Alfred-android/.../notify/`)

| File | Cosa fa |
|---|---|
| `AppNotificationListener.kt` | `NotificationListenerService`: scarta le notifiche permanenti, i riepiloghi, quelle di Alfred e i doppioni. Prende titolo e testo, filtra gli OTP e, secondo la categoria dell'app, manda `app.notification` con `DeviceCommands.postEvent` (POST /device/event, funziona anche ad app chiusa) |
| `NotificationRules.kt` | le regole: stato del pacco (`parsePackage`), importo ed esercente (`parseExpense`, solo con parole come «pagamento», «addebito», «acquisto»), impegno nel messaggio (`isCommitment`), OTP (`isOtp`) |
| `AppNotifyPrefs.kt` | categoria per app, app viste di recente e `installedApps` (tutte le app con un'icona nel launcher, solo i nomi). `rows` prepara l'elenco: attive, viste di recente, tutte le altre. Stato del permesso |
| `SettingsScreen.AppNotifySection` | Impostazioni › **Notifiche delle app**: il permesso, una casella di ricerca e l'elenco a gruppi (attive, viste di recente, «Mostra tutte le app») con il menu Ignora / Pacchi / Spese / Messaggi (`AppCategoryRow`) |
| `AndroidManifest.xml` | il servizio con `BIND_NOTIFICATION_LISTENER_SERVICE` e, in `<queries>`, l'intent `MAIN/LAUNCHER`. Da Android 11 serve per vedere i nomi delle altre app, senza chiedere `QUERY_ALL_PACKAGES` |

### Backend (`alfred-backend/alfred_agents/app_notifications.py`)

| Pezzo | Cosa fa |
|---|---|
| `AppNotifications.handle(uid, p)` | punto d'ingresso da `service.on_device` (WebSocket o POST /device/event, tipo `app.notification`). Secondo filtro OTP, poi pacco, spesa o messaggio |
| `_package` | tabella `app_packages` (una riga per pacco, chiave = app + codice di tracking o titolo). Se lo stato cambia: evento `package.update` e, per «in consegna», «da ritirare» e «problema», un avviso |
| `_expense` | tabella `app_expenses` (importo, valuta, esercente), tenuta 400 giorni |
| `_message` | freno di 10 l'ora, poi `MessageIntent` (event / reminder / none, titolo, giorno, ora, luogo) dal modello veloce. Si scarta se la data è passata o oltre 120 giorni |
| `_propose` | turno marcato come automatico (`from_trigger`): `propose_calendar_event` oppure, per un promemoria con l'ora, `imposta_sveglia`. Le card vanno all'app, più una push «Dal messaggio di …» |

**Tool:**
- `pacchi_in_arrivo` (Alfred);
- `spese_dalle_notifiche(giorni)` (Alfred e Finanze).

**Regole:** nuovo evento `package.update` in `triggers.py`. La condizione `contains` filtra per parole dell'app,
del pacco o dello stato. Esempio: «quando un pacco è in consegna, accendi la suoneria».

## Come si attiva

1. App › Impostazioni › **Notifiche delle app** › «Apri» → attivare Alfred nell'elenco di Android.
2. Cerca l'app (o «Mostra tutte le app») e scegli la categoria. Le app che hanno mandato notifiche compaiono anche
   tra le «viste di recente».

### Perché prima comparivano solo alcune app

All'inizio l'elenco mostrava solo le app che avevano mandato una notifica **dopo** il permesso, al massimo 40.
Restavano fuori quelle che mandano solo notifiche permanenti (musica, navigazione) e quelle con notifiche già nella
tendina. Ora:
- l'elenco parte da tutte le app installate con un'icona;
- appena il servizio si collega (`onListenerConnected`), le app con notifiche già presenti diventano «viste». Le
  notifiche non vengono lette;
- un'app viene segnata come vista prima dei filtri, quindi anche se manda solo notifiche permanenti. Quelle
  notifiche restano comunque non lette.

## Test

`alfred-backend/tests/test_app_notifications.py`:
- OTP scartati;
- stato del pacco con un solo evento per cambio;
- la spesa tiene solo importo ed esercente;
- un messaggio con un appuntamento diventa una card (turno automatico, testo tra delimitatori);
- niente se non c'è un impegno o la data è passata;
- freno dei messaggi;
- evento `package.update`.

Le regole del telefono le ho controllate con gli stessi esempi in Python. Nel progetto Android non ci sono test
unitari.
