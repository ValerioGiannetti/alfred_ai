# Regole suggerite dalle abitudini

## Cosa fa

Alfred nota le cose che chiedi sempre allo stesso modo e ti propone di farle da solo con una regola
«quando… allora…». La regola parte solo se la confermi con la card «Nuova regola».

Esempi:
- ogni sera dal lunedì al venerdì verso le 22:30 chiedi «metti la sveglia alle 6:45» → «Vuoi che lo faccia da
  solo?» → regola `time.daily` alle 22:30, giorni lun-ven;
- ogni mattina chiedi «che tempo fa» verso le 7:30 → regola alle 7:25: la risposta ti aspetta;
- quando esci dal lavoro chiedi «lista della spesa» → regola `place.exit` «Lavoro».

## Cosa si annota (e cosa no)

Solo le cose **chieste da te**, mai quelle nate da regole, obiettivi o iniziative di Alfred:
- comandi al telefono: sveglia singola (quelle che si ripetono sono già un'abitudine), timer, «non disturbare»
  (`device_control._run`, parametro `habit`);
- messaggi di chat brevi, fino a 60 caratteri, senza foto e senza date precise. Saluti, conferme e «sì, fallo»
  sono esclusi (`norm_chat`).

Per ognuno: cosa, l'istruzione per la regola, giorno della settimana e ora. Se è successo entro 20 minuti
dall'arrivo o dall'uscita da un luogo segnato, anche il **nome** di quel luogo (`places.recent_transition`).

**Nessuna posizione e nessuna cronologia dei luoghi.** Dei contatori sui luoghi proposti all'inizio non c'è stato
bisogno: basta sapere, nel momento in cui chiedi una cosa, se sei appena arrivato o uscito da un luogo. L'ultima
uscita resta solo in memoria.

Le annotazioni stanno 28 giorni nella tabella `events` (tipo `routine.seen`) e si cancellano tutte quando spegni
la funzione.

## Il codice: `alfred-backend/alfred_agents/routine_miner.py`

| Pezzo | Cosa fa |
|---|---|
| `norm_chat(text)` | messaggio → chiave confrontabile, oppure `None` se non va annotato |
| `RoutineMiner.record / record_chat` | annota una cosa (se la funzione è accesa) con l'eventuale luogo |
| `find_patterns(rows)` | solo codice. **Luogo**: la stessa cosa in almeno 3 giorni diversi, entro 20 min dallo stesso arrivo/uscita. **Ora**: almeno 3 giorni diversi a ±30 minuti; se cade solo dal lunedì al venerdì → giorni feriali, altrimenti i giorni ripetuti almeno 2 volte (o ogni giorno se è sparsa su quasi tutta la settimana). Per le domande in chat la regola parte 5 minuti prima |
| `candidates(uid)` | gli schemi trovati, meno quelli già proposti (`routine_suggestions`) e quelli che sono già una regola |
| `propose(uid, p)` | card `trigger.create` con la regola pronta (azione `ask`, massimo 2 volte al giorno), valida 24 ore, più una push. Conferma → `Triggers.add`, stato «accepted»; Annulla → «rejected», non torna più |
| `tick()` | ogni 10 minuti; dalle 3:40 alle 6, una volta per notte e per utente: pulizia oltre i 28 giorni e al massimo **una** proposta |
| `forget(uid)` | cancella le annotazioni (spegnendo la funzione) |
| `data(uid)` | stato e ultime proposte, per le Impostazioni |

**Tool** (Alfred, Agenda, Comunicazioni… cioè dovunque ci sono le regole): `abitudini_notate(attive)`, per
«che abitudini hai notato?» e «smetti di propormi regole».

**Protocollo:** `routine.update {on}` dall'app. `autonomy.data` contiene `routines {on, recent}`.

## Le regole create

Sono regole normali (`triggers.py`), visibili e sospendibili in Impostazioni › Autonomia. Una regola con
un'azione che esce da Alfred (per esempio la sveglia sul telefono, che parte da una regola) chiede comunque
conferma con la card, a meno di un'autorizzazione permanente valida anche per le regole.

## App Android

Impostazioni › Autonomia › **Abitudini notate**: un interruttore e le ultime 5 proposte (proposta, accettata o
scartata).

## Test

`alfred-backend/tests/test_routine_miner.py`:
- normalizzazione dei messaggi;
- sveglia dei giorni feriali → regola alle 22:30 dal lunedì al venerdì;
- domanda in chat → regola 5 minuti prima;
- il luogo vince sull'ora;
- niente abitudine se sparsa o troppo rara;
- interruttore e oblio;
- una proposta scartata non torna;
- conferma → regola creata, Annulla → ricordato.
