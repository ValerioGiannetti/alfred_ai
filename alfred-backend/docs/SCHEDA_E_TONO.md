# Spostare un allenamento sulla scheda, e il tono del briefing

Il codice scritto per due problemi segnalati: il briefing salutava con «Buongiorno Valerio» invece di usare il
carattere di Alfred, e spostare un allenamento creava un evento in calendario invece di cambiare la scheda.

## 1. Come rivolgersi all'utente

**Problema.** Il carattere comune (`skills/_carattere.md`) dice di dare del Lei e chiamare l'utente «signore».
La skill del briefing però diceva «caldo ma essenziale» e «Buongiorno <nome>», e al modello arrivava solo il nome.
Vinceva l'istruzione più vicina, quella del briefing.

**Soluzione.** La forma di cortesia non è più lasciata al modello: la decide il codice dal profilo.

`skills.address_line(profile)`:

| Profilo | Riga per il modello |
|---|---|
| età sotto i 18 anni, con nome | per nome e con il tu (ragazzi di casa) |
| sesso F | «signora», del Lei, niente nome di battesimo |
| tutti gli altri adulti | «signore», del Lei, niente nome di battesimo |

La riga arriva in due punti:
- **in ogni turno di chat**, nella sezione `## Come rivolgerti` del contesto (`service._context`): vale per Alfred
  e per tutti gli esperti;
- **nel briefing programmato** (`briefing.build` → `briefing_text`), dove sostituisce «Nome dell'utente».

Skill aggiornate:
- briefing: tono di Alfred, saluto «Buongiorno, signore.» / «Buonasera, signore.», «ha un'email» invece di «hai»;
- cuoco e personal trainer: tolti «tono caldo» e «tono motivante», che portavano al registro da animatore;
- l'esempio di domanda del trainer passa al Lei.

## 2. Spostare un allenamento sulla scheda

### Lo smistamento

`brain.training_guard(text, route, experts)` si applica dopo `project_guard`, in `Brain.route`. Interviene
quando il messaggio contiene:
- un verbo di spostamento: sposta, anticipa, posticipa, rimanda, salta, «non posso», cambia giorno/orario;
- e una parola dell'allenamento: allenamento, palestra, sessione, scheda, workout, corsa…

Se lo smistamento aveva scelto solo l'Agenda (o nessuno), il messaggio va al Personal Trainer. Se c'erano anche
altri esperti, la scelta resta com'è.

In più:
- la skill di Alfred ha la regola «spostare un allenamento → personal_trainer, MAI agenda»;
- l'Agenda sa che gli allenamenti del programma non vanno in calendario;
- ci sono 4 esempi nuovi per il router.

### La modifica della scheda (`plans.py`)

`ExpertOut.move_days` è una lista di `DayMove`:

| Campo | Significato |
|---|---|
| `from_day` | giorno in cui la sessione è ora |
| `to_day` | giorno in cui va (uguale a `from_day` se cambia solo l'ora) |
| `time` | nuovo orario d'inizio, facoltativo |
| `only_this_week` | vale solo questa volta («oggi non posso») oppure per sempre («d'ora in poi») |

`move_day(by_day, from, to, time)`:
- scambia i due giorni: la sessione va su `to_day` con il suo orario (o quello nuovo), e su `from_day` finisce
  ciò che c'era su `to_day`. Se era riposo, `from_day` diventa riposo;
- stesso giorno con un orario: cambia solo l'ora d'inizio. L'orario resta sul primo esercizio, perché l'app crea
  un solo promemoria per sessione;
- se `from_day` è un giorno di riposo non c'è nulla da spostare (ritorna `False`).

`apply_update` applica gli spostamenti prima delle altre modifiche (`replace_days`, `item_ops`).

### Solo per questa settimana

La scheda è un modello settimanale: senza altro, uno spostamento «solo per oggi» resterebbe anche le settimane
dopo. Per questo `_apply_plan` (in `service.py`), quando `only_this_week` è vero, salva nel programma (campo
`_temp_moves` del sorgente) lo scambio inverso:

```json
{"from": "WED", "to": "MON", "time": "18:00", "time_back": "19:00", "revert_on": "2026-12-17"}
```

- `revert_on` è il giorno dopo la più lontana tra le due date coinvolte, calcolate con `next_date()` (oggi
  compreso);
- `time` e `time_back` sono gli orari originali dei due giorni, così anche gli orari tornano com'erano.

`revert_temp_moves(user_id)` rifà lo scambio inverso per gli spostamenti scaduti, salva il programma e manda
`plan.data` a tutti i telefoni dell'utente: l'app non ha bisogno di modifiche. Viene chiamata:
- ogni 30 minuti, per tutti gli utenti con spostamenti temporanei (`revert_all_temp_moves`, ciclo in
  `rest_new.py`);
- quando l'app chiede la scheda;
- prima di ogni nuova modifica alla scheda.

Gli spostamenti «per sempre» cambiano la scheda e basta.

## 3. Test

In `tests/test_plan_moves.py`:
- spostamento su un giorno di riposo, scambio, cambio d'orario, giorni di riposo;
- calcolo delle date;
- smistamento al trainer (e non per «sposta la riunione»);
- forma di cortesia per adulti, signore e ragazzi, e la riga nel briefing;
- spostamento solo per questa settimana: salvato, non ripristinato prima della data, ripristinato dopo con gli
  orari originali; spostamento per sempre senza ripristino.

`tests/test_assistant.py` ora controlla che il briefing contenga «signore» e non il nome.
