# Obiettivi che cercano sul web e ricerche che si ripetono

## Il problema

Hai creato l'obiettivo «cerca un'auto per marzo», ma non poteva funzionare:
- i passi di un obiettivo li fa sempre un **esperto**, mai Alfred in persona;
- l'istruzione di `goal_create` suggeriva viaggi, comunicazioni, pratiche, finanze e agenda, e **nessuno di questi
  aveva la ricerca sul web**. Ce l'avevano solo Alfred, Istruzione, Officina, gli ingegneri e Business, più
  `web_search` per Nutrizionista e Personal Trainer;
- una ricerca di annunci va rifatta ogni pochi giorni, ma un passo non sapeva ripetersi.

## Cosa cambia

### 1. Ricerca sul web per chi lavora con fatti che cambiano (`tools.py`)

| Esperto | Strumenti aggiunti |
|---|---|
| Concierge, Casa, Spesa | `web_search`, `site_crawl` |
| Viaggi, Finanze, Pratiche | `web_search`, `deep_research`, `site_crawl` |

Agenda, Comunicazioni, Briefing e DevOps restano senza: non ne hanno bisogno.

Nelle SKILL di questi sei esperti c'è una regola nuova: prezzi, annunci, offerte, disponibilità, orari e regole in
vigore si **cercano**, non si inventano, con prezzo e link di ogni risultato. Pratiche resta sui siti ufficiali
per le normative.

### 2. Passi che si ripetono (`goals.py`)

- **Campo `ogni_giorni`** in `goal_create` (per ogni passo), `goal_step_add` e `goal_step_edit` (`0` = smetti di
  ripetere). Nel database sono le colonne `repeat_days` e `history`, aggiunte da sole ai database esistenti in
  `GoalStore.setup`.
- **`next_repeat(g, step, now, tz)`**: la prossima data è oggi + N giorni. Il passo si chiude invece di ripetersi
  se quella data supera la **scadenza** dell'obiettivo, o se il **passo seguente** del piano arriva prima (il
  piano va avanti: «a marzo proponi la migliore»).
- **`GoalStore.repeat`**: il passo torna «da fare», e il risultato di questa volta si aggiunge a `history` (gli
  ultimi 6.000 caratteri).
- **`step_task`**: per un passo che si ripete l'esperto riceve quello che ha già trovato e l'istruzione di segnalare
  **solo le novità** (annunci nuovi, prezzi cambiati, cose sparite) con prezzo e link. Se non c'è niente di nuovo
  risponde «Niente di nuovo».
- **`service.run_goal_step`**: «Niente di nuovo» resta solo nel diario dell'obiettivo, senza messaggi in chat né
  notifiche ogni tre giorni.
- **L'istruzione di `goal_create`** dice quali esperti sanno cercare sul web (`WEB_EXPERTS`) e che una ricerca da
  ripetere è un passo con `ogni_giorni`, seguito dal passo che decide.

### 3. App Android

Nella sezione Obiettivi un passo che si ripete mostra «↻ ogni 3 giorni» (`GoalStep.repeatDays`).

## Limiti

- Siti come AutoScout24 o Subito spesso bloccano la lettura automatica delle pagine (`site_crawl`). Resta quello
  che restituisce la ricerca: titolo, estratto con il prezzo, link. Di solito basta per segnalare un annuncio.
- Le ricerche passano da Tavily: vanno solo le parole cercate, niente documenti personali.
- Senza `TAVILY_API_KEY` sul server la ricerca risponde «non disponibile». Per controllare che la chiave ci sia,
  senza mostrarla: `grep -c '^TAVILY_API_KEY=.\+' /opt/alfred_ai/.env` deve dare 1.

## Il tuo obiettivo dell'auto

Dopo il deploy, i passi affidati a Viaggi, Finanze, Pratiche, Concierge, Casa o Spesa cercano davvero. Per farli
ripetere: «ricontrolla gli annunci ogni 3 giorni» (Alfred usa `goal_step_edit` con `ogni_giorni=3`). Se il passo è
affidato a Comunicazioni o Agenda: «affida la ricerca degli annunci a Finanze».

## Test

`alfred-backend/tests/test_goals.py`:
- il passo si ripete con la storia e senza doppioni;
- la ripetizione si ferma alla scadenza o al passo dopo;
- «Niente di nuovo» resta nel diario;
- `ogni_giorni` dagli strumenti;
- un database vecchio riceve le colonne nuove;
- tutti gli esperti indicati per le ricerche hanno davvero `web_search`.
