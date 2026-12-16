# «Esci adesso»: Alfred ti dice quando partire

## Cosa fa

Alfred guarda il prossimo impegno dell'agenda che ha un luogo. Poi calcola quanto ci vuole per arrivarci da dove
sei e ti avvisa:

1. **«Tra poco si parte»**, 10 minuti prima dell'ora di partenza;
2. **«Esci adesso»**, all'ora di partenza (inizio dell'impegno − viaggio − margine). Ha il pulsante **Naviga**,
   che apre Google Maps con la destinazione e il mezzo già scelti;
3. **«Sei in ritardo»**, se 5 minuti dopo sei ancora nello stesso luogo segnato. Ha il pulsante **Avvisa**: Alfred
   cerca chi ti aspetta e ti propone il messaggio con la solita card. Non manda niente da solo.

Puoi anche chiederlo: «quando devo uscire?», «a che ora parto per il dentista?» (tool `quando_uscire`).

## Il codice: `alfred-backend/alfred_agents/leave_by.py`

| Pezzo | Cosa fa |
|---|---|
| `is_physical(location)` | scarta i luoghi che sono link (Meet, Zoom, Teams, «online») |
| `departure(start, travel, margin)` | ora di partenza = inizio − viaggio − margine |
| `stage(now, start, depart, sent)` | quale avviso tocca adesso: `soon` → `now` → `late`, uno per giro, mai due volte |
| `Travel.minutes(origin, dest, mode)` | minuti di viaggio. Google Routes API se c'è `GOOGLE_MAPS_API_KEY` (con il traffico in auto); se manca o risponde con un errore, OSRM gratuito (senza traffico, + 25%). Per piedi e bici senza Google è una stima in linea d'aria. Risultati in cache per 10 minuti |
| `LeaveBy.upcoming` | impegni delle prossime 3 ore con un luogo vero. L'agenda si legge al massimo ogni 15 minuti per utente |
| `LeaveBy.place_of` | luogo dell'impegno → coordinate. Prima cerca tra i luoghi salvati, poi Nominatim (OpenStreetMap). In cache |
| `LeaveBy.origin` | da dove parti: il luogo segnato in cui sei (`places.current`). Altrimenti chiede la posizione al telefono (`location.now`), solo nelle 2 ore prima e al massimo 3 volte per impegno, per non consumare batteria |
| `LeaveBy.plan` | mette insieme destinazione, partenza e tempo di viaggio (ricalcolato al massimo ogni 15 minuti). Se sei già a meno di 300 m, non avvisa |
| `LeaveBy.tick` | il giro ogni 5 minuti, dalle 6 alle 23 |
| `LeaveBy.deliver` | push + messaggio in chat con `link` (Naviga) e, per il ritardo, `suggestion` (Avvisa). All'«esci adesso» lancia l'evento delle regole `leave.time` |
| `LeaveBy.explain` | la risposta del tool `quando_uscire`; chiesto da te, prende subito la posizione del telefono |

**Tool** (Alfred e Agenda): `quando_uscire(impegno)` e `avvisi_partenza(attivi, mezzo, margine)`.

**Impostazioni** (`user_settings`):
- `leave_alerts`: acceso di default;
- `leave_mode`: auto, piedi, mezzi o bici;
- `leave_margin`: minuti di margine, da 0 a 60, default 10.

Si cambiano a voce: «avvisami per l'uscita con i mezzi», «metti 15 minuti di margine», «spegni gli avvisi di
partenza».

**Cosa si salva:** solo, per oggi, quali avvisi sono già partiti (`leave_sent`). Nessuna cronologia di posizioni
o percorsi. La posizione del telefono resta in memoria per 25 minuti, poi si butta.

## «C'è traffico?» (tool `traffico`)

«Sto tornando a casa, c'è traffico?», «quanto ci metto ad arrivare in ufficio?», «come sono le strade verso
Milano?».

- `LeaveBy.traffic(uid, destinazione, mezzo)`:
  - **destinazione**: prima i luoghi salvati, cercati per nome o per tipo (casa, lavoro); poi un indirizzo
    (Nominatim). Vuoto = casa;
  - **partenza**: il luogo segnato in cui sei, altrimenti la posizione del telefono in quel momento.
- `Travel.route` restituisce `minutes` (con il traffico), `static` (a strada libera, solo Google e solo in auto),
  `km` e `source`. Il campo `routes.staticDuration` viene chiesto a Google insieme alla durata.
- `traffic_level(minutes, static)`:
  - **scorrevole**: ritardo fino a 3 minuti o al 10%;
  - **intenso**: almeno 10 minuti e almeno il 35%;
  - **un po' di traffico**: in mezzo.
- Senza Google (chiave assente o Routes API non permessa) la risposta lo dice: è una stima a strada libera.
- Il tool ce l'hanno Alfred, Agenda e Viaggi. Le frasi «c'è traffico», «traffico verso/per…», «come sono le
  strade», «quanto ci metto ad arrivare/andare/tornare» aggiungono l'esperto Viaggi (`routing_cues.CUES`).
  «Traffico respinto», o traffico insieme a server, container o sito, resta a DevOps (`EXCLUDE["viaggi"]`).
  Volutamente non sono frasi «di Alfred» (`ALFRED_OWN`), perché quelle spegnerebbero gli altri esperti: «sto
  tornando a casa, cosa manca nella spesa?» deve restare alla Spesa.

## Niente doppioni con i consigli

Il consiglio «Ora di prepararsi» (`advisor.py`, segnale `leave` di `overview.signals`) faceva lo stesso lavoro di
«esci adesso». `proactive._advice` ora lo salta quando gli avvisi di partenza sono accesi.

## Regole «quando… allora…»

Nuovo evento `leave.time` in `triggers.py`. La condizione `contains` filtra per parole del titolo o del luogo.
Esempio: «quando devo uscire per la palestra, metti il telefono in silenzioso».

## App Android

- `ChatPayload.link` / `ChatLink(label, url)` in `Protocol.kt` e `ChatMessage.link` nel repository.
- In `ChatScreen.MessageBubble` il pulsante apre il link (Google Maps) con `ACTION_VIEW`.

## Da fare sul server

1. Google Cloud Console → **Routes API** abilitata, con la fatturazione collegata. Sulla chiave, in
   «Limitazioni API», lasciare solo Routes API.
2. `.env` di `/opt/alfred_ai`: basta la `GOOGLE_PLACES_API_KEY` del concierge, se la Routes API è abilitata nello
   stesso progetto e la chiave la permette. Una chiave diversa va in `GOOGLE_MAPS_API_KEY`, che ha la precedenza.
   Poi riavviare `alfred`.

Senza la chiave funziona lo stesso, con OSRM (senza traffico e senza mezzi pubblici veri).

## Test

`alfred-backend/tests/test_leave_by.py`:
- luoghi online scartati;
- sequenza degli avvisi;
- impostazioni con i limiti;
- link di Google Maps;
- Google con traffico;
- passaggio a OSRM se Google risponde con un errore;
- stima a piedi;
- evento `leave.time`;
- giro completo: «esci adesso» una sola volta, con Naviga.
