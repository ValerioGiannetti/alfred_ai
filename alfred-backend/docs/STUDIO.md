# Studio: modalità ripasso, esercizi e quiz, PDF del corso

Spiegazione del codice aggiunto alla sezione Studio. File coinvolti:

| File | Cosa contiene |
|---|---|
| `alfred_agents/study.py` | tabelle nuove, lezioni, esercizi, sessioni di ripasso, tool del Tutor |
| `alfred_agents/study_pdf.py` | i due PDF: dispensa del corso e scheda di esercizi |
| `alfred_agents/service.py` | nuove operazioni `study.update` e la card del PDF in chat |
| `rest_new.py` | `GET /files/study/{id}.pdf` |
| `skills/istruzione/SKILL.md` | come il Tutor usa i nuovi strumenti |
| App: `ui/screens/StudyReview.kt` | scelta della modalità, sessione, rapporto, lezione, card del PDF |
| App: `ui/screens/StudyScreen.kt` | pulsanti Oggi / Ripasso, menu PDF, lezione per tappa |

---

## 1. I dati

Prima c'erano percorsi, tappe e schede (domanda/risposta con il metodo Leitner). Ora si aggiungono:

| Tabella | Una riga è | Campi principali |
|---|---|---|
| `study_lessons` | la lezione di una tappa | `body` (markdown), `key_points` (JSON), `sources` (JSON) |
| `study_exercises` | un quiz o un esercizio aperto | `kind` quiz/open, `question`, `options`, `answer_index`, `solution`, `explanation`, `difficulty` 1-3, scatola `box`/`due`, `attempts`, `right`, `last_correct` |
| `study_sessions` | una sessione di ripasso | `mode`, `total`, `correct`, `report` (JSON del rapporto) |
| `study_answers` | una risposta in una sessione | `item` (card/quiz/open), `item_id`, `topic_idx`, `correct` |

`study_cards` riceve la colonna `topic_idx` (a quale tappa appartiene la scheda). `Study.setup()` la aggiunge con
`ALTER TABLE` solo se manca, così i database esistenti si aggiornano da soli e le schede vecchie restano senza
tappa.

Eliminare una tappa (`delete_topic`) toglie la sua lezione e fa scalare le lezioni dopo; schede ed esercizi di
quella tappa restano ma senza tappa. Eliminare un percorso cancella anche lezioni, esercizi e sessioni.

## 2. Esercizi e quiz

`add_exercises(uid, pid, items, today)` controlla ogni esercizio e restituisce `(aggiunti, problemi)`:
- **quiz**: da 2 a 6 risposte tutte diverse, `answer_index` dentro l'elenco. Il vero/falso è un quiz con due
  risposte;
- **open**: la soluzione è obbligatoria (markdown, con il procedimento);
- niente domande vuote o già presenti nel percorso.

Gli scartati tornano al Tutor con il motivo («3: answer_index deve indicare una delle risposte»), così corregge
solo quelli.

Gli esercizi usano **le stesse scatole delle schede** (`INTERVALS` 1, 2, 4, 8, 16 giorni). Un esercizio sbagliato
torna domani e finisce nel «Ripasso di oggi» e nel briefing del mattino (`briefing()` ora conta schede +
esercizi).

`exercise_result(..., advance)`:
- `advance=True` (ripasso programmato): giusto → scatola dopo, sbagliato → scatola 1;
- `advance=False` (ripasso extra o esame): giusto → nulla cambia; sbagliato → scatola 1, di nuovo domani.
  Un ripasso fatto «in più» non deve spostare in avanti il ripasso programmato, ma un errore va recuperato.

`_card_answer` applica la stessa regola alle schede.

## 3. Modalità ripasso

```
app: study.update {op: session_start, pathId, mode, topics?}
server: Study.start_session → study.session {sessionId, mode, items, timeLimitS?}
app: per ogni domanda  study.update {op: answer, sessionId, item, itemId, correct}
app: alla fine         study.update {op: session_finish, sessionId}
server: Study.finish_session → study.report + study.data aggiornati
```

Le quattro modalità (`MODES`):

| Modalità | Domande | Effetto sulle scatole |
|---|---|---|
| `oggi` | schede ed esercizi in scadenza oggi; senza percorso, di tutti i percorsi | programmato (`advance`) |
| `tutto` | tutto il percorso o le tappe scelte, mescolato, massimo 40 | extra |
| `errori` | schede con errori ancora in scatola 1-2, esercizi sbagliati l'ultima volta | programmato |
| `esame` | solo quiz ed esercizi, 15 a caso; tempo: 60 s a quiz, 240 s a esercizio | extra |

Ogni risposta si salva subito in `study_answers` (con la tappa), quindi se l'app si chiude a metà non si perde
nulla. La chiave `(session_id, item, item_id)` impedisce di contare due volte la stessa domanda. A sessione chiusa
non si accettano più risposte.

`finish_session` calcola il rapporto:
- `correct`, `total`, `percent`. All'esame `total` è il numero di domande previste: quelle saltate o rimaste
  quando finisce il tempo contano come errori (`unanswered`). Negli altri ripassi conta solo ciò che hai fatto;
- `grade`: voto in decimi, solo all'esame;
- `topics`: giuste/totali per tappa;
- `weak`: tappe con almeno 2 domande e meno del 70% giuste (`WEAK`), con i **punti chiave della lezione** da
  rileggere subito.

Il rapporto si salva nella sessione: chiedere di nuovo `session_finish` restituisce lo stesso rapporto.

## 4. Lezioni

`save_lesson` salva o riscrive la lezione di una tappa (fino a 12 punti chiave e 10 fonti). Le lezioni servono a
tre cose:
- si leggono nell'app (pulsante «Lezione» sulla tappa);
- i punti chiave compaiono nel rapporto quando sbagli quella tappa;
- sono il contenuto del PDF del corso.

## 5. I PDF (`study_pdf.py`)

`Study.pdf(uid, pid, kind, solutions, topics, today)` raccoglie percorso, lezioni, schede ed esercizi e chiama
`study_pdf.build` in un thread (reportlab è sincrono). Niente viene salvato sul server: il PDF si rigenera a ogni
richiesta, quindi è sempre aggiornato.

**Dispensa del corso** (`kind="corso"`):
1. copertina: materia, obiettivo, livello, per chi, numeri del percorso, data;
2. indice delle tappe con lo stato (✓ fatta, ▶ in corso) e «lezione da scrivere» dove manca;
3. per ogni tappa: lezione, riquadro «Punti chiave», tabella delle schede, esercizi numerati;
4. soluzioni in fondo (se `solutions`) e fonti con i link.

**Scheda di esercizi** (`kind="esercizi"`):
- intestazione con Nome e Data, istruzioni brevi;
- quiz con le caselle ☐ A, B, C…, esercizi aperti con le righe per rispondere (più righe se difficili);
- soluzioni su pagine separate, oppure nessuna soluzione (`solutions=false`, per un compito o una verifica).

Il markdown delle lezioni è tradotto da `markdown()`: titoli, elenchi, blocchi di codice in monospazio, tabelle
con le barre. `inline()` protegge prima `<`, `>`, `&`, poi traduce `**grassetto**`, `*corsivo*`, `` `codice` `` e i
link. I font sono DejaVu (accenti, ³, ≥, ☐), con ripiego sui font base se mancano. Il corsivo usa
DejaVuSans-Oblique solo se è installato (`fonts-dejavu-extra`); altrimenti resta normale.

**Endpoint**: `GET /files/study/{path_id}.pdf?kind=corso|esercizi&solutions=true|false&topics=1,2` con il token
dell'utente:
- senza token → 401;
- percorso di un altro o tipo sconosciuto → 404;
- tappe non numeriche → 400.

## 6. Tool del Tutor

| Tool | A cosa serve |
|---|---|
| `study_lesson_save` | salva la lezione di una tappa |
| `study_exercises_add` | scheda di esercizi: quiz ed esercizi aperti su una tappa |
| `study_exercises` | elenca gli esercizi con le risposte nascoste, per il quiz in chat |
| `study_exercise_result` | esito di un esercizio fatto in chat |
| `study_progress` | punteggi delle ultime sessioni e tappe deboli |
| `study_pdf` | prepara il PDF: imposta `Turn.study_pdf`, il servizio manda `study.pdf` e in chat compare la card «Apri / Condividi» |
| `study_cards_add` | ora accetta anche `topic_idx` |

Se mancano lezioni, `study_pdf` lo dice al Tutor con i numeri delle tappe. Il Tutor chiede all'utente se vuole
che le scriva prima.

## 7. App Android

- **Card del percorso**: «Oggi N» (ripasso programmato) e «Ripasso» (apre la scelta della modalità e delle
  tappe); sotto, l'ultimo risultato, per esempio «Ultimo ripasso (Simulazione d'esame): 12/15 · voto 8,0».
- **Menu**: Scheda di esercizi e quiz, Scrivi le lezioni mancanti (chiedono al Tutor), PDF del corso, PDF
  esercizi con o senza soluzioni.
- **Sessione** (`StudySessionScreen`):
  - schede: mostra la risposta, poi «La sapevo» / «Non la sapevo»;
  - quiz: scegli, «Controlla», risposta giusta in verde e spiegazione. All'esame non c'è «Controlla»: l'esito si
    vede solo nel rapporto;
  - esercizi aperti: scrivi la risposta, «Mostra la soluzione», giudica tu. Con «Fammi correggere dal Tutor»
    passi esercizio e risposta alla chat;
  - esame: conto alla rovescia, rosso nell'ultimo minuto; allo scadere la sessione si chiude da sola;
  - uscire a metà: scegli se vedere il risultato o uscire.
- **Rapporto**: voto o punteggio, barre per tappa, «Da ripassare» con i punti chiave e «Rispiegamelo», «Ripassa
  gli errori».
- **PDF**: `ModelFiles.downloadStudyPdf` lo scarica sempre nuovo con il token, poi `openFile` lo apre con il
  lettore PDF del telefono (o lo condivide se non c'è).

## 8. Test

In `tests/test_study_review.py` (8 test):
- validazione degli esercizi;
- scatole e briefing;
- le quattro modalità e il rapporto, con le tappe deboli e i punti chiave;
- il voto con le domande saltate;
- eliminazione di tappe e percorsi;
- i due PDF, controllati leggendone il testo con pypdf;
- markdown in linea;
- i tool del Tutor;
- WebSocket ed endpoint end-to-end.

Nota: `reportlab` mancava in `requirements.txt` anche se lo usava già la scheda di stampa dell'Officina. Ora
c'è.
