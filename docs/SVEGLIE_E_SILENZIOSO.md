# Sveglie, timer e «Non disturbare» (comandi al telefono)

Alfred ora può comandare il telefono Android:
- «svegliami alle 7», «sveglia dal lunedì al venerdì alle 6:45 per la palestra»;
- «timer 10 minuti per la pasta»;
- «che sveglie ho?», «togli la sveglia delle 7»;
- «non disturbarmi per un'ora», «togli il non disturbare»;
- e, se lo accendi, il **silenzioso durante gli impegni**: «Non disturbare» si accende all'inizio degli impegni in
  agenda e si spegne alla fine.

## Le regole

- **Niente card quando lo chiedi tu.** Sono azioni solo sul tuo telefono e si annullano subito: per un timer una
  conferma sarebbe scomoda. Se invece il comando nasce da una **regola**, da un **obiettivo** o dall'iniziativa di
  Alfred, passa dalla card di conferma (`_propose`). Questi tipi (`device.alarm`, `device.timer`, `device.dnd`) non
  sono tra quelli autorizzabili in modo permanente.
- **Alfred dice «fatto» solo se il telefono l'ha fatto.**
  - Il telefono risponde con l'esito.
  - Se l'app era chiusa, il comando parte con una notifica dati Firebase: Alfred dice «inviato», non «fatto».
- **Silenzioso negli impegni.** Valgono tutti gli impegni tranne quelli di tutto il giorno e quelli segnati
  «libero» in Google Calendar.
  - Le accensioni automatiche non toccano un «Non disturbare» messo da te.
  - Gli spegnimenti automatici tolgono solo quello acceso da Alfred.
  - «Togli il non disturbare» detto da te lo spegne comunque.

## Come funziona

### Il canale dei comandi

```
Esperto (Agenda o Alfred) → tool imposta_sveglia / imposta_timer / sveglie_attive / annulla_sveglia / non_disturbare
  └─ device_control.py · _run
       ├─ chiesto dall'utente in questo messaggio → DeviceControl.send(uid, cmd, args)
       └─ nato da regola/obiettivo/iniziativa     → _propose(...) → card → alla conferma: send(...)
DeviceControl.send:
  1. app collegata → WebSocket device.command {reqId, cmd, args}; aspetta device.result (max 8 s)
  2. nessuna risposta o app chiusa → notifica dati Firebase {type: device.command, reqId, cmd, args}
     (sveglia l'app; il telefono esegue e manda l'esito a POST /device/event)
  3. niente di tutto questo → «telefono non raggiungibile»
```

| Comando | Argomenti | Cosa fa il telefono |
|---|---|---|
| `alarm.set` | `id, time "HH:MM", date?, days [1..7], label` | sveglia singola (data, o la prossima volta che arriva l'ora) o che si ripete |
| `timer.set` | `id, seconds, label` | timer |
| `alarm.list` | — | elenco di sveglie e timer (`data.items`) |
| `alarm.cancel` | `match` | toglie per id, etichetta, ora, «timer» o «tutte» |
| `dnd.set` | `on, minutes?` | accende o spegne «Non disturbare»; con i minuti si spegne da solo |
| `dnd.plan` | `windows [{start, end (ms), title}]` | programma il silenzioso degli impegni |

### Sul telefono (`Alfred-android/…/device/`)

- **`AlfredAlarms.kt`: sveglie e timer.**
  - `AlarmManager.setAlarmClock` dà un orario esatto e mostra l'icona della sveglia nella barra.
  - Le sveglie sono salvate in SharedPreferences.
  - Quando scattano compare la notifica «Sveglie e timer», con il suono della sveglia che si ripete
    (`FLAG_INSISTENT`) e i pulsanti **Spegni** e **Ancora 5 minuti**. È a schermo intero se Android lo permette;
    da Android 14 va consentito.
  - Le sveglie che si ripetono si riprogrammano da sole.
- **`DndControl.kt`: «Non disturbare».**
  - Serve il permesso «Accesso Non disturbare».
  - `set` funziona su tua richiesta; `applyPlan` riceve le finestre degli impegni e programma accensione e
    spegnimento con AlarmManager. Funziona anche senza rete.
  - La preferenza `ours` ricorda se il silenzioso l'ha acceso Alfred.
- **`DeviceReceiver.kt`** riceve gli allarmi e i pulsanti della notifica.
- **`DeviceCommands.kt`** esegue i comandi e risponde. Con l'app chiusa, `postResult` manda l'esito a
  `/device/event`.
- **Come arrivano i comandi:**
  - **dal WebSocket:** `AlfredRepository.answerDeviceCommand`;
  - **da Firebase:** `AlfredMessagingService` (tipo `device.command`).
- **Dopo un riavvio:** `BootReceiver` riprogramma sveglie e piano del silenzioso.
- **Impostazioni → «Sveglie e silenzioso»** contiene:
  - l'elenco di sveglie e timer, con «Togli»;
  - l'interruttore «Silenzioso durante gli impegni», che manda `device.settings {dndMeetings}` al server;
  - i permessi «Accesso Non disturbare» e «Sveglia a schermo intero».

### Sul server: il silenzioso negli impegni

- **`DeviceControl.tick`.** Ogni 15 minuti, per chi ha `dnd_meetings` acceso:
  1. `dnd_windows` legge da Google Calendar gli impegni di oggi e domani (salta quelli di tutto il giorno, i
     «liberi» e quelli già finiti);
  2. `push_dnd_plan` li manda al telefono **solo se sono cambiati**, controllando un'impronta salvata nelle
     impostazioni.
- **Quando l'app si collega,** `on_connect` rimanda il piano.
- **Quando cambi l'interruttore,** `on_settings` lo salva e manda subito il piano, oppure un piano vuoto se lo
  spegni.

## File

**Backend**
- `alfred_agents/device_control.py`: `DeviceControl` (invio, esiti, piano del silenzioso, ciclo) e i tool.
- `protocol.py`: `device.command`, `device.result`, `device.settings`.
- `service.py`: `on_device` (esiti e impostazioni, da WebSocket o HTTP); `on_connect` manda il piano.
- `rest_new.py`: crea e avvia `DeviceControl`; nuovo endpoint `POST /device/event`.
- `alfred_google/calendar.py`: gli eventi «liberi» hanno `free: true`.
- `tools.py`: i tool vanno ad Agenda e ad Alfred.
- `routing_cues.py`: sveglia, timer, non disturbare, silenzioso vanno ad Agenda.

**Android**
- `device/` (4 file nuovi), `AlfredRepository`, `AlfredMessagingService`, `BootReceiver`, `SettingsScreen`,
  `SettingsRepository`, `MainViewModel`, `Protocol.kt`.
- Manifest: `USE_FULL_SCREEN_INTENT`, `ACCESS_NOTIFICATION_POLICY`, `DeviceReceiver`.

**Test** (`tests/test_device_control.py`):
- sveglia e timer chiesti dall'utente, senza card;
- da una regola serve la card;
- con l'app chiusa il comando parte via Firebase;
- telefono in errore o muto;
- la risposta di un altro utente viene ignorata;
- finestre del silenzioso (niente tutto il giorno, liberi o già finiti) e invio solo se cambiano;
- giorni della settimana.

## Da fare sul telefono, una volta
1. Dopo l'aggiornamento: Impostazioni di Alfred → **Sveglie e silenzioso**.
2. Su Android 14 o più recente, **«Sveglia a schermo intero» → Consenti**.
3. Se vuoi il silenzioso negli impegni, accendi l'interruttore e concedi **«Accesso Non disturbare»** ad Alfred.
