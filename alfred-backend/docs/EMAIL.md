# Email importanti e allegati

Perché un preventivo arrivato per email non era stato segnalato, e cosa cambia nel codice.

## Le cause

1. **La ricerca del briefing** prendeva solo le email non lette delle ultime 24 ore e **escludeva
   «Promozioni»**. I preventivi delle aziende finiscono spesso lì.
2. **L'ordine** dipendeva solo dall'etichetta «Importante» di Gmail e dai mittenti che leggi sempre. Un
   preventivo da un mittente nuovo restava in fondo, o fuori dalle prime 8.
3. **Gli allegati** si leggevano solo su richiesta esplicita (`read_attachment`: «solo se l'utente lo chiede»).
   Nessuno guardava dentro il PDF.

## `alfred_agents/mail_triage.py`

`score(msg, attachments, habit, has_attachment, newsletter)` dà a ogni email un punteggio con motivi
leggibili:

| Segnale | Punti |
|---|---|
| parola chiave nell'oggetto o nel nome dell'allegato (preventivo, fattura, contratto, scadenza, appuntamento…) | +3 per categoria |
| la stessa parola solo nell'anteprima | +1 |
| allegato da documento (PDF, Word, Excel, ODT) | +2 (+1 se si sa solo che c'è un allegato) |
| mittente che leggi sempre (`mail_habits`) | +3 |
| etichetta «Importante» di Gmail | +1 |
| newsletter | −3 |
| mittente che ignori sempre | −5 |

Da 3 punti in su l'email è **importante**; da 5 merita un **avviso subito**. Un preventivo PDF con «preventivo»
nell'oggetto arriva a 5. Nei nomi dei file `_`, `-` e `.` valgono come spazi, così «Offerta_economica.pdf» viene
riconosciuto.

`digest(gmail, uid, id)` legge l'email intera e, se è importante, il testo del **primo allegato da documento**:
le prime 3 pagine, fino a 2.500 caratteri. Gli allegati **sensibili** (referti, documenti d'identità, codice
fiscale, buste paga, estratti conto, CU/730) non vengono mai letti da soli: compare solo una nota. L'utente può
chiederne la lettura esplicitamente.

## Dove si usa

- **Briefing** (`briefing.py`):
  - oltre alla ricerca di prima, fa `is:unread newer_than:2d has:attachment` in tutte le categorie tranne
    «Social»;
  - le email trovate solo con quella ricerca entrano se il punteggio le dice importanti;
  - si ordina per punteggio, e per le prime 3 importanti `digest` legge l'allegato;
  - in `briefing_text` compaiono il tag `[importante: preventivo]` e l'inizio dell'allegato tra delimitatori,
    come testo di terzi.

  La skill del briefing dice di metterle per prime e di riportare chi, cosa, importo e scadenza, senza
  inventare cifre.
- **Avviso subito** (`service.mail_alert`, collegato a `MailHabits.on_new` in `rest_new.py`):
  - per ogni email nuova in arrivo, se il punteggio arriva a 5, parte una push con chat del tipo «📎 Preventivo
    in arrivo — Rossi Impianti: … — allegato «preventivo_112.pdf»»;
  - solo tra le 7 e le 22; di notte resta per il briefing del mattino;
  - poi partono come prima le regole «quando… allora…».
- **Agente Comunicazioni** (`read_email`):
  - mostra «Valutazione: IMPORTANTE (motivi)»;
  - se c'è un allegato da documento non sensibile, chiede all'agente di leggerlo **subito** con
    `read_attachment` e di riportare i dati chiave;
  - gli allegati sensibili sono segnati «leggilo SOLO se l'utente lo chiede».

  La skill aggiunge la ricerca con `has:attachment` in tutte le categorie.
- **Allegati Excel** (`attachments.py`): i `.xlsx` ora si leggono, valori delle celle per riga, senza
  librerie in più.

## Cosa non fa ancora

PDF scansionati e foto di documenti non hanno testo. Per leggerli servirebbe il modello di visione, già usato
per le foto del cibo: è un possibile passo successivo.

## Test

In `tests/test_mail_triage.py`:
- punteggio di preventivi, offerte nel nome del file, newsletter, mittenti;
- lettura dell'allegato PDF, sì; del referto, no;
- briefing che trova il preventivo in «Promozioni» e ne mostra l'importo;
- Excel.
