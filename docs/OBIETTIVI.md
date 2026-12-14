# Obiettivi lunghi: Alfred segue una cosa per giorni, un passo alla volta

«Segui la pratica del rimborso», «organizza le vacanze di agosto», «trovami un'auto usata entro marzo».
Finora Alfred lavorava solo nel turno della conversazione, o su regole «quando… allora…». Ora può prendersi
un **obiettivo** e portarlo avanti nel tempo.

## Come si usa
1. Chiedi ad Alfred. Lui chiama `goal_create` con:
   - titolo e risultato atteso;
   - scadenza (facoltativa);
   - un **piano di passi**, ognuno con esperto, istruzione e data.
2. Arriva una **card**: l'obiettivo parte solo se confermi. Il piano lo correggi a voce: «sposta il passo 2 a
   lunedì», «aggiungi un passo per l'assicurazione», «salta il passo 3».
3. I passi partono da soli alla loro data, in background. Quando un passo finisce il risultato arriva in chat,
   con l'etichetta dell'esperto e «🎯 titolo · passo N»; se l'app è chiusa arriva anche una push. Puoi rispondere
   lì («sì, manda la mail»), perché il messaggio entra nella cronologia.
4. Nell'app: menu → **Obiettivi**. Avanzamento, piano con lo stato di ogni passo, diario; pulsanti Pausa,
   Riprendi, Segna raggiunto, Chiudi, Chiedi ad Alfred.
5. Nel briefing del mattino c'è una riga per ogni obiettivo aperto, con l'avanzamento e il prossimo passo.

## Sicurezza
- Creare un obiettivo passa da una card di conferma.
- Dentro i passi, le azioni verso l'esterno (email, prenotazioni, eventi) restano **card da confermare**. I passi
  girano come le regole (`from_trigger`), quindi valgono solo le autorizzazioni che hai dato anche «per le regole».
- Niente di irreversibile da solo. Restano valide le regole che c'erano già: documenti mai ai modelli, allegati
  sensibili solo su richiesta.

## Backend — `alfred-backend/alfred_agents/goals.py`

### Dati (SQLite)
| Tabella | Cosa contiene |
|---|---|
| `goals` | titolo, risultato atteso, scadenza, stato (`active`, `waiting`, `paused`, `done`, `cancelled`), passi fatti oggi |
| `goal_steps` | passi in ordine: esperto, istruzione, data, stato (`todo`, `running`, `waiting`, `done`, `skipped`), attesa (email o data), errori, risultato |
| `goal_log` | il diario: piano, passi, attese, email arrivate, errori, scadenze, cambi di stato |

### Il motore — `GoalRunner`
Ogni 5 minuti:
- per ogni obiettivo attivo prende il **primo passo non finito**. Parte se è arrivata la sua data, o se la sua
  attesa è scaduta;
- al massimo **3 passi al giorno** per obiettivo, uno alla volta;
- scadenza superata → un avviso, una volta sola: «continuo, sposto la scadenza o chiudo?».

Un passo (`AlfredService.run_goal_step`):
- l'esperto riceve un compito con l'obiettivo, il risultato atteso, il piano con i passi già fatti, il diario
  recente e il passo da fare (`step_task`);
- lavora **senza bloccare la chat**: il lucchetto dell'utente serve solo a scrivere in cronologia e consegnare.

Esito del passo:
- **fatto**: il risultato va nel diario e nella chat, poi tocca al passo successivo;
- **in attesa** (`goal_wait`, strumento dell'esperto):
  - di un'**email**: si sblocca quando arriva una mail da quel mittente o con quella parola nell'oggetto (aggancio
    all'arrivo delle email in `rest_new.py`). L'istruzione del passo riceve la novità;
  - di una **data**: riparte quel giorno.
  - Se l'attesa scade senza novità, il passo riparte con l'indicazione di sollecitare o di chiederti cosa fare.
    L'attesa predefinita è 7 giorni.
- **obiettivo raggiunto** (`goal_complete`): si chiude, anche prima della fine del piano, e arriva il resoconto;
- **errore**: si riprova il giorno dopo. Al secondo errore l'obiettivo va **in pausa** e te lo dice;
- **fine del piano**: «Piano completato».

Un passo rimasto «in corso» per un riavvio del server riparte da solo.

### Strumenti
- **Di Alfred**: `goal_create` (con card), `goal_list`, `goal_status`, `goal_update` (pausa, riprendi, chiudi,
  completa), `goal_step_edit`, `goal_step_add`.
- **Di ogni esperto**, attivi solo durante un passo: `goal_wait`, `goal_complete`.

### Limiti
Al massimo 5 obiettivi aperti per persona, 12 passi per obiettivo e 3 passi al giorno per obiettivo.

### Protocollo con l'app
`goals.request` → `goals.data {goals, enabled, message}`; `goals.action {id, action: pause|resume|cancel|complete}`.

### Istruzioni
In `skills/alfred/SKILL.md`: quando proporre un obiettivo (non per promemoria singoli né per «quando X fai Y»).
In `skills/_carattere.md`: la promessa «la aggiorno io» è ammessa solo per un obiettivo confermato.

## App Android
- `net/Protocol.kt`: `Goal`, `GoalStep`, `GoalLogItem`, `GoalsData`, `GoalAction`.
- `AlfredRepository` e `MainViewModel`: `goals`, `requestGoals()`, `goalAction()`.
- `ui/screens/GoalsScreen.kt`: elenco degli obiettivi aperti e chiusi, piano, diario e azioni. Se è vuoto mostra
  degli esempi da toccare, che aprono la chat.
- Menu laterale → Sapere e progetti → **Obiettivi**.

## Test
- `tests/test_goals.py`:
  - date dei passi;
  - la card prima dell'avvio, con alias ed etichette degli esperti;
  - piano non valido e limite di obiettivi;
  - passi alla loro data e piano completato;
  - attesa di un'email e sblocco;
  - attesa scaduta che sollecita;
  - obiettivo raggiunto prima della fine;
  - errori e pausa;
  - 3 passi al giorno;
  - scadenza avvisata una volta;
  - strumenti dell'esperto solo dentro un passo;
  - modifiche al piano;
  - un altro utente che non vede gli obiettivi;
  - ripartenza dopo un riavvio.
- `tests/test_delegate.py::test_passo_di_un_obiettivo_arriva_in_chat_e_in_cronologia`: percorso completo con il
  protocollo dell'app.
