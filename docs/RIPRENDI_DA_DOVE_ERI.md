# «Riprendi da dove eri rimasto»: i fili aperti

## Il problema

Con Alfred si fa quasi tutto in chat: studio, obiettivi, idee, progetti. Il server però conserva solo gli ultimi 60
messaggi, e quando un esperto risponde ne legge solo gli ultimi 12.

Ciò che finisce nelle sezioni dell'app non si perde: argomenti dello Studio, passi degli Obiettivi, Progetti,
piani di Business. Un discorso lasciato a metà in chat, invece, esce presto da quella finestra. Può essere una
lezione spiegata a voce, un'idea senza i concorrenti o una scelta rimandata. A quel punto Alfred non sa più dove
eravate arrivati.

## Cosa cambia

Ogni discorso interrotto diventa un **filo aperto**: un titolo e una nota di una o due righe su dove si è arrivati
e cosa manca. Per esempio: «Studio reti neurali: spiegata la backpropagation, mancano gli esercizi 3–5».

- **Card «Riprendi» in cima alla chat.**
  - Mostra i 3 fili più recenti.
  - Toccandone uno, l'app scrive in chat «Riprendiamo: …» e Alfred riparte dalla nota.
  - Dal menu ⋮ scegli «Fatto» oppure «Non mi interessa più».
  - La card si riduce a una riga toccando il titolo.
- **«Dove eravamo?»**: Alfred elenca i fili aperti (tool `fili_aperti`) e propone di riprendere il più recente.
- **«Segna qui»** oppure **«ricordami dove sono arrivato»**: salva subito il punto. La nota la scrive Alfred
  (tool `segna_qui`).
- **«Fatto»** oppure **«lascia stare»** su un filo: lo chiude (tool `chiudi_filo`).
- **Briefing del mattino**: aggiunge la riga «Lasciato a metà: …».
- **In ogni turno** i 3 fili più recenti entrano nel contesto. Così «riprendiamo lo studio» funziona anche quando
  risponde direttamente il Tutor.

## Come nasce un filo (`alfred-backend/alfred_agents/threads.py`)

1. **Turni in sospeso.** Dopo ogni turno, `on_chat` chiama `ThreadTracker.add(utente, testo, risultati)`, che
   conserva in memoria domanda, risposta ed esperti.
2. **Quando si scrive la nota.** Nei casi seguenti `flush` passa i turni in sospeso e i fili già aperti al
   **modello veloce** (`brain.structured(ThreadNote)`):
   - **cambio d'argomento**: gli esperti del nuovo turno sono tutti diversi da quelli del turno prima;
   - **silenzio**: 30 minuti senza messaggi (`tick`, ogni 2 minuti);
   - **troppi turni**: 10 turni in sospeso;
   - **spegnimento del server**: `stop`, per non perdere i discorsi in corso.
3. **Cosa decide il modello** (`ThreadNote`):
   - `open=false`: l'argomento è chiuso o era una domanda secca (meteo, una curiosità, un'azione già fatta). Non
     nasce nessun filo;
   - `same_as=n`: gli scambi continuano un filo già aperto, quindi la nota viene **aggiornata**;
   - altrimenti nasce un **filo nuovo**, con titolo, nota e area (studio, obiettivo, progetto, business, ricerca,
     casa, viaggio, altro);
   - `closes=[…]`: fili aperti che questi scambi hanno concluso.
4. **Dopo ogni cambiamento** `push_threads` manda la lista aggiornata (`threads.list`) a tutti i dispositivi.

**Archivio.** La tabella è `threads` (utente, titolo, nota, area, stato, creato, aggiornato). Gli stati possibili
sono `open`, `done`, `dismissed` ed `expired`. Un filo aperto che nessuno tocca da 30 giorni diventa `expired`, sia
all'avvio sia nel giro periodico.

## Privacy (le regole di CLAUDE.md)

- **Email**: per i turni di Comunicazioni e del Briefing, al modello delle note arriva solo «posta controllata» o
  «briefing della giornata». Mittenti, testi e codici delle mail non gli arrivano mai. C'è un test che lo verifica.
- **Documenti personali**: `threads.py` non importa `documents.py`.
- **Dati di salute**: il modello delle note vede solo testi già passati in chat. Ai modelli vanno solo se
  l'interruttore è acceso, quindi non c'è nessun dato nuovo.
- **La nota stessa**: il prompt vieta di metterci numeri di documenti, password, codici o indirizzi email.
- **Dove restano**: i fili stanno sul database del tuo server, mai nel repo.

## Messaggi tra app e server

| Messaggio | Direzione | Contenuto |
|---|---|---|
| `threads.request` | app → server | chiede i fili aperti (anche a ogni collegamento) |
| `threads.update` | app → server | `{id, op: done\|dismiss}` |
| `threads.list` | server → app | `{threads: [{id, title, note, area, updated}]}` |

## Android

| File | Cosa fa |
|---|---|
| `net/Protocol.kt` | `ThreadItem`, `ThreadList`, `ThreadRef` e costanti `threads.*` |
| `data/AlfredRepository.kt` | `threads` (StateFlow), `requestThreads()` al collegamento, `closeThread(id, op)` che toglie subito il filo dalla card |
| `ui/components/ResumeCard.kt` | la card: intestazione riducibile, fino a 3 fili, tocco per riprendere, menu ⋮ Fatto / Non mi interessa più |
| `ui/screens/ChatScreen.kt` | card sopra i messaggi; il tocco manda «Riprendiamo: titolo» |

## File toccati nel backend

- `threads.py`: nuovo modulo.
- `service.py`: `thread_tracker.add` in `on_chat`, sezione «Fili aperti» in `_context`, `on_threads` e
  `push_threads`.
- `briefing.py`: riga «Lasciato a metà».
- `tools.py`: `THREAD_TOOLS` per Alfred.
- `routing_cues.py`: in `ALFRED_OWN` le frasi «dove eravamo», «segna qui», «ricordami dove sono arrivato», «cosa
  avevo lasciato a metà», «fili aperti».
- `protocol.py`: i messaggi `threads.*`.
- `rest_new.py`: avvio del modulo.
- `skills/alfred/SKILL.md`: nuova sezione «Riprendere da dove si era rimasti».

## Test

`tests/test_threads.py` verifica:

- archivio: ordine, aggiornamento, chiusura, scadenza;
- nota scritta al cambio d'argomento e non prima;
- aggiornamento di un filo esistente e chiusura di quelli conclusi;
- domande secche ignorate;
- silenzio di 30 minuti e limite di turni;
- email mai al modello delle note;
- errore del modello che non disturba;
- i tool;
- i testi per contesto e briefing;
- i messaggi dell'app;
- tool e frasi di Alfred.

## Limiti

- **Riavvio improvviso**: i turni in sospeso stanno in memoria. Con uno spegnimento normale le note si scrivono
  prima di chiudere, ma con un riavvio improvviso (crash) si perdono gli ultimi turni non ancora annotati.
- **Cambio d'argomento allo stesso esperto**: si riconosce dal cambio di esperto. Se resti con lo stesso esperto ma
  cambi argomento, la nota si scrive dopo 30 minuti di silenzio o dopo 10 turni. In quel caso la nota riguarda il discorso
  più recente, e un filo già aperto per il primo resta com'era.
