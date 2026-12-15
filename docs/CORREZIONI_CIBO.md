# Correggere il riconoscimento del cibo

**Prima.** Il riconoscimento delle foto dei pasti a volte sbagliava, e si poteva solo togliere la spunta a un
alimento, o scrivere le kcal a mano se l'analisi falliva. In più, una descrizione mandata **insieme** alla foto
veniva ignorata dal server.

## Cosa si può fare ora (scheda del risultato, app Android)

| Azione | Cosa succede |
|---|---|
| **«Non è giusto? Dimmi cos'è» → Rianalizza** (es. «carbonara, porzione piccola», anche dettato con il microfono della tastiera) | il server rianalizza **la stessa foto** seguendo la tua indicazione, che ha la precedenza; la foto serve per le quantità |
| **Tocco su un alimento ✏️** → cambi i **grammi** | kcal e macro si ricalcolano subito in proporzione, sul telefono |
| **Tocco su un alimento ✏️** → cambi il **nome** | il server stima solo quell'alimento («risotto ai funghi 300 g») e lo sostituisce; il resto non cambia |
| **+ Aggiungi alimento** (es. «pane», 50 g) | lo stima e lo aggiunge al pasto |
| Analisi fallita | compare subito «Dimmi cos'è», oltre a «Riprova» e alle kcal a mano |

**Impara dalle correzioni.**
- Quando cambi il nome di un alimento, o correggi il piatto riconosciuto, l'app manda al server
  `food.correction {wrong, right}`, per esempio «riso» → «risotto ai funghi».
- Il server ne tiene le ultime 50 per utente (`food_corrections`) e passa le 15 più recenti al modello a ogni foto
  nuova: «correzioni fatte da questo utente in passato».
- Con il tempo sbaglia meno sui piatti che mangi spesso. Le foto non vengono salvate per questo.

## Come funziona

**Backend**
- `alfred_food/analyzer.py`:
  - con foto e `text` insieme, il testo diventa una **correzione** (`hints`): «L'UTENTE CORREGGE: nella foto c'è
    …», con la precedenza su ciò che si vede;
  - `learned` (le correzioni passate) si aggiunge agli `hints`;
  - senza foto resta l'analisi dalla descrizione, come prima.
- `alfred_food/prompt.py`: `user_prompt(..., hints)`.
- `alfred_food/vision.py`: `analyze(..., hints)` per Groq/OpenAI, Anthropic e il ripiego.
- `alfred_food/corrections.py`: `FoodCorrections` (`add`, `recent`), tabella `food_corrections`.
- `service.py · on_food`:
  - `food.correction` → salva;
  - `food.analyze` → aggiunge `learned` e analizza.
- `protocol.py`: `food.correction`.
- `rest_new.py`: crea `FoodCorrections`.

**Android**
- `AlfredRepository`:
  - `analyzeFood(..., correction)`;
  - `lookupFoodItem(text)`: una richiesta a parte, con la sua risposta, che non tocca l'analisi in corso;
  - `sendFoodCorrection`.
- `FoodResultSheet`:
  - alimenti modificabili (`FoodEditDialog`, `scaledTo`);
  - «+ Aggiungi alimento»;
  - campo «Dimmi cos'è» (`CorrectBox`).
- `PlanScreen`: collega i nuovi pulsanti, sia per la foto sia per il pasto scritto a mano.

**Test** (`tests/test_food_corrections.py`):
- foto con correzione: resta un'analisi della foto, con la correzione e le correzioni passate nel prompt;
- archivio delle correzioni: le non-correzioni vengono scartate, per lo stesso errore vince l'ultima, ogni utente
  ha le sue.
