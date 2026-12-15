# Luoghi: arrivi e partenze

Alfred sa quando arrivi o esci da un posto che **hai definito tu**.

| Cosa dici | Cosa succede |
|---|---|
| «questa è casa mia», «segna questo posto come lavoro» | salva il luogo con la posizione attuale del telefono (posizione precisa, al massimo 200 m di errore) |
| «la palestra è in via Roma 10, Milano» | salva il luogo dall'indirizzo (OpenStreetMap) |
| «quali luoghi ho?», «togli il bar», «togli tutti i luoghi» | elenco e cancellazione, anche dal telefono |
| «quando arrivo a casa ricordami di innaffiare le piante» | regola con l'evento `place.enter` (la conferma con un tocco, come le altre regole) |
| «non avvisarmi al supermercato» | spegne gli avvisi già pronti di quel luogo |

**Avvisi già pronti.** Arrivano al massimo una volta ogni 3 ore per luogo:
- **supermercato**, quando ci arrivi, se la lista della spesa non è vuota: «Sei vicino a Esselunga: in lista ci
  sono latte, pane…»;
- **lavoro**, quando esci, se in agenda c'è qualcosa nelle prossime 4 ore: «Prossimo impegno: … alle …».

**Il quadro della giornata** sa dove sei, per esempio «Dove sei: Casa (dalle 18:05)». Così le risposte e il
Consigliere ne tengono conto.

## Privacy

- **Nessuno storico degli spostamenti.** Il server conserva solo i luoghi che hai definito e **l'ultimo** stato
  (tabella `place_state`, una riga per utente). Nessun percorso.
- **La posizione esatta del telefono** si legge solo quando chiedi di segnare un luogo, e serve solo a salvarlo.
- **L'indirizzo** va a OpenStreetMap una volta, solo quando lo dici tu.
- **Sul telefono** il geofencing di Google Play controlla l'entrata e l'uscita dai cerchi. Al server arriva solo
  «entrato o uscito dal luogo n».

## Come funziona

```
«questa è casa mia»
  → Agenda o Alfred: segna_luogo(nome="Casa", tipo="casa")
       → Places.phone_position → DeviceControl.send("location.now")
            → telefono: PlaceFences.currentLocation (GPS, al massimo 12 s) → {lat, lng, accuracy}
       → Places.add (stesso nome = aggiorna)
       → Places.sync_phone → DeviceControl.send("places.set", {places})
            → telefono: PlaceFences.set → geofence DWELL 2 min + EXIT

Arrivo (dopo 2 minuti nel cerchio) o uscita:
  telefono: GeofenceReceiver → POST /device/event {type: place.event, payload: {placeId, transition}}
  server:   service.on_device → Places.event
              1. place_state: dove sei adesso
              2. triggers.emit("place.enter" | "place.exit", {place, kind})  → regole dell'utente
              3. _builtin: lista della spesa (supermercato) / prossimo impegno (uscita dal lavoro)
                 → push + messaggio in chat
```

- **Quando l'app si collega,** il server le rimanda l'elenco dei luoghi (`on_connect`).
- **Dopo un riavvio o un aggiornamento,** `BootReceiver` li registra di nuovo: Android cancella le geofence.

## Permessi sul telefono (una volta)

In Impostazioni di Alfred vai in **Luoghi**:
1. **Posizione precisa → Consenti.**
2. **«Consenti sempre» → Impostazioni → Autorizzazioni → Posizione → Consenti sempre.** Senza questo permesso gli
   arrivi e le partenze funzionano solo con l'app aperta.

## File

**Backend**
- `alfred_agents/places.py`: classe `Places` (dati, telefono, indirizzi, eventi, avvisi) e i tool `segna_luogo`,
  `luoghi`, `togli_luogo`, `avvisi_luogo`.
- `triggers.py`: eventi `place.enter`/`place.exit`, condizione `place`, segnaposto `{place}`.
- `overview.py`: «Dove sei».
- `protocol.py`: `place.event`.
- `service.py`: `on_device` passa gli eventi a `Places.event`; `on_connect` rimanda i luoghi al telefono.
- `device_control.py`: `send(..., timeout_s)`, perché la posizione può richiedere qualche secondo.
- `rest_new.py`: crea `Places`; `/device/event` accetta `place.event`.
- `tools.py`: i tool vanno ad Alfred e ad Agenda.
- `routing_cues.py`: «questa è casa mia», «segna questo posto», «i miei luoghi», «quando arrivo a…».

**Android**
- `places/PlaceFences.kt`: elenco, geofence, posizione attuale.
- `places/GeofenceReceiver.kt`.
- `DeviceCommands`: `places.set`, `location.now`, `postEvent`.
- `BootReceiver`, `SettingsScreen` (sezione Luoghi).
- Manifest: posizione precisa e in background, ricevitore.
- `build.gradle`: `play-services-location`.

**Test** (`tests/test_places.py`):
- segnare un luogo dalla posizione del telefono e mandarlo al telefono;
- stesso nome = aggiornamento;
- posizione troppo imprecisa;
- indirizzo non trovato;
- arrivo al supermercato con la lista, senza doppioni, e regole;
- uscita, avvisi spenti, luogo di un altro;
- niente storico, e «Dove sei» nel quadro;
- condizioni, chiavi e testi delle regole sui luoghi.
