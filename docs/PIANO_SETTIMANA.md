# Piano della settimana

**La domenica alle 18:30** Alfred ti manda in chat la proposta per la settimana che arriva, con il pulsante
**Approva**. Puoi chiederla anche quando vuoi con «preparami la settimana» o «com'è la mia settimana?».

Ecco un esempio:

> **La settimana dal 21/12 al 27/12**
> 🏋️ **Allenamenti**
> - Mercoledì → alle 07:00 (mercoledì alle 18:00 hai un impegno)
> - Venerdì → a sabato alle 18:00 (venerdì è pieno di impegni)
> - Al solito orario: lunedì
>
> 🍽️ **Pasti** (dal tuo programma) …
> 🥫 **Da usare prima**: Latte (scade il 22/12)
> 🛒 **Spesa**: approvando aggiungo alla lista gli ingredienti della settimana…
> 📌 **Da tenere d'occhio**: giornate piene: martedì (6 impegni); compleanni: Luca (24/12)

Con **Approva**, oppure «sì, applica il piano della settimana»:
- gli allenamenti si spostano **solo per questa settimana**, con lo stesso meccanismo di «oggi non posso»: dopo la
  sessione la scheda torna com'era;
- gli ingredienti dei pasti della settimana vanno nella lista della spesa, tolto quello che c'è già in dispensa.

Il piano **non** crea eventi in Google Calendar. Puoi correggerlo a voce, per esempio «sposta mercoledì alle 20»:
lo fa il personal trainer come sempre.

## Come funziona (`alfred_agents/week_planner.py`)

I conti li fa il **codice**; il modello non stima niente.

| Pezzo | Cosa fa |
|---|---|
| `week_dates` | la settimana che arriva: da lunedì se è domenica, altrimenti da oggi a domenica |
| `_events` | gli impegni da Google Calendar, esclusi quelli di tutto il giorno e quelli «liberi» |
| `plan_training` | per ogni sessione della scheda attiva: se all'orario solito c'è un impegno (con 15 minuti di margine), cerca un altro orario libero lo stesso giorno tra 7:00 e 21:30, partendo da quelli vicini al solito; se non c'è, un giorno di riposo libero; altrimenti la segnala |
| `session_minutes` | durata della sessione dagli esercizi (serie, ripetizioni, recuperi), tra 30 e 150 minuti |
| `busy_days` | giornate piene: almeno 6 ore di impegni oppure 5 impegni |
| `build` | mette insieme allenamenti, pasti del programma, cose in scadenza in dispensa, giornate piene e compleanni della rubrica |
| `text` | il messaggio |
| `apply` | gli spostamenti con `service._apply_plan` (`move_days` con `only_this_week`) e la spesa con `household.shopping_from_plan` |
| `tick` (ogni 5 minuti) | la domenica dalle 18:30 (`WEEK_PLAN_DAY`, `WEEK_PLAN_TIME`), una volta a settimana per utente; non manda niente a chi non ha programmi attivi |

**La proposta in sospeso** si salva nelle impostazioni dell'utente (`week_plan_pending`) e si applica una sola
volta.

**I tool**, dati ad Alfred:
- `prepara_settimana`;
- `applica_piano_settimana`.

Frasi come «piano della settimana» e «preparami la settimana» restano ad Alfred, senza passare da un esperto.

**Spegnerlo:** basta l'impostazione `week_plan: false`.

## Test (`tests/test_week_planner.py`)
- quale settimana viene presa;
- allenamenti negli spazi liberi: lunedì resta, mercoledì cambia orario, venerdì va in un giorno di riposo;
- testo e giornate piene;
- approvazione: spostamenti solo per questa settimana e spesa, applicati una volta sola.
