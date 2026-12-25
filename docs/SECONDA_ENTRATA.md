# Seconda entrata: dall'idea giusta per te ai guadagni del mese

## Cosa fa

Chiedi «aiutami a trovare una seconda entrata». L'esperto Business ti segue in cinque passi:

1. **Profilo.** Ti chiede una volta sola:
   - competenze;
   - ore a settimana vere;
   - budget;
   - rischio accettato;
   - quanto vorresti in più al mese;
   - vincoli. Per esempio: se sei dipendente, il contratto ha un'esclusiva?
2. **Idee con i conti.** Propone 5–8 idee adatte a te. Per ognuna **cerca sul web i prezzi reali** di servizi o
   prodotti simili e stima ore per unità, unità realistiche al mese, spese e settimane al primo incasso.
3. **Classifica fatta dal codice, non dal modello.** `evaluate` calcola il guadagno al mese, limitato dalle tue ore,
   e gli euro all'ora. Poi dà un punteggio che tiene conto dell'obiettivo, del budget, del rischio, della velocità e
   delle competenze. Ne esce una tabella ripetibile, con i motivi.
4. **Piano di 30 giorni.** Quando scegli un'idea, diventa un obiettivo che Alfred segue in background
   (`goal_create`):
   - settimana 1: un **test veloce** con soldi veri o quasi, cioè 3 clienti pilota o una pagina con lista d'attesa;
   - settimane 2–3: i primi clienti, anche con la ricerca dei lead se è un servizio;
   - settimana 4: il bilancio.
5. **Incassi del mese.** Dici «ho preso 300 € per un sito, ci ho messo 10 ore» e Alfred segna incasso e ore.
   «Come va?» ti mostra mese per mese incassi, ore ed euro all'ora, con un **giudizio onesto**: in crescita, in calo,
   pagato poco per il tempo, lontano dall'obiettivo dopo tre mesi. Il primo del mese il briefing ti dice com'è andato
   il mese prima.

**Nell'app**, in cima alla sezione Business, c'è la card «Seconda entrata». Mostra l'idea scelta, l'ultimo mese
rispetto all'obiettivo con una barra, gli euro all'ora e il giudizio. Se non hai ancora scelto, mostra la classifica
delle idee. Ha due pulsanti, «Registra un incasso» e «Andamento».

## Come si calcola (`alfred-backend/alfred_agents/side_income.py · evaluate`)

- **Tempo disponibile.** Ore al mese = ore a settimana × 4,33. Le unità vendibili sono al massimo (ore disponibili −
  ore fisse) ÷ ore per unità. Se la stima del modello le supera, si tagliano e lo si dice: «con 8 ore a settimana
  arrivi a 2 progetti al mese, non 10».
- **Guadagno ed euro all'ora.** Guadagno al mese = prezzo × unità − costi ricorrenti. Euro all'ora = guadagno ÷ ore
  totali.
- **Punteggio (0–100):**

  | Voce | Peso |
  |---|---|
  | Quanto si avvicina all'obiettivo | fino a 35 |
  | Euro all'ora (pieni da 40 €/h) | fino a 20 |
  | Velocità al primo euro (≤ 2, ≤ 6, ≤ 12 settimane) | 15 / 10 / 5 |
  | Uso delle competenze | fino a 20 |
  | Base | 10 |
  | Spesa iniziale oltre il budget | −25 |
  | Rischio sopra quello accettato | −15 per ogni livello |

- **`verdict`** guarda l'ultimo mese (obiettivo, euro all'ora, «poco» sotto 12 €/h) e la tendenza degli ultimi tre.

I riferimenti di 40 €/h e 12 €/h sono soglie pratiche per un'entrata extra, non regole di legge: si cambiano in
cima al file.

## Regole dell'esperto (SKILL Business, sezione «Seconda entrata»)

- I numeri sono stime e va detto.
- Prima di spendere c'è sempre un test veloce.
- **Fisco:** un'entrata extra va dichiarata. Le strade di solito sono la prestazione occasionale (se è davvero
  saltuaria), la partita IVA forfettaria o altre forme. Per scegliere serve un commercialista, e Alfred non dà
  cifre fiscali senza fonte.
- **Niente promesse facili:** niente «guadagni sicuri» o «reddito passivo senza lavoro», e diffidenza verso
  trading, schemi piramidali e corsi «diventa ricco».

## File

- **Backend:**
  - `side_income.py`: tabelle `income_profile`, `income_ideas`, `income_log`; `IncomeStore`; `evaluate`;
    `verdict`; tool `entrata_profilo`, `entrata_valuta`, `entrata_scegli`, `entrata_guadagno`,
    `entrata_andamento`;
  - `tools.py`: i tool a Business, che ha già quelli degli obiettivi;
  - `routing_cues.py`: «seconda entrata», «guadagnare extra», «arrotondare», «ho guadagnato 300…»;
  - `briefing.py`: la riga del primo del mese;
  - `protocol.py`: `income.request` e `income.data`;
  - `service.py`: `push_income`;
  - `rest_new.py`: avvio del modulo.
- **Android:**
  - `BusinessScreen.kt`: `IncomeCard`;
  - `Protocol.kt`: `IncomeData`, `IncomeIdea`, `IncomeMonth`, `IncomeProfile`;
  - `AlfredRepository.kt` e `MainViewModel.kt`.

## Test

`tests/test_side_income.py` verifica:
- i conti e il limite delle ore;
- punteggio con budget, rischio, velocità ed euro all'ora bassi;
- il giudizio (crescita, calo, lontano dall'obiettivo, raggiunto);
- il percorso completo: profilo mancante, classifica, proposte sostituite, scelta, incassi, andamento, dati per l'app;
- il briefing del primo del mese;
- routing e tool.
