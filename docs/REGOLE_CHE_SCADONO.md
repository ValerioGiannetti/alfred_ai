# Regole che scadono e promemoria che si correggono

## Il problema

L'utente ha chiesto: «quando esco dal lavoro ricordami di passare da Ikea, solo per ieri, senza calendario».
Il giorno dopo l'avviso è tornato. Quando ha scritto «questo promemoria è sbagliato, era solo di ieri», Alfred
non si è corretto.

Le cause erano due:
1. **Le regole valevano per sempre.** `trigger_create` non aveva modo di dire «una volta» o «fino al giorno X».
   La regola «quando esci da Lavoro → avvisami: passa da Ikea» è stata creata senza scadenza e il modello non
   l'ha detto.
2. **Alfred non vedeva l'avviso.** L'avviso di una regola (`notify_user`) andava in chat e nelle notifiche, ma
   non nella cronologia che il modello legge. Così «questo promemoria» non si collegava a niente, e
   tantomeno al numero della regola.

## La soluzione

### Regole con scadenza (`triggers.py`)

- Due condizioni nuove nella regola, salvate nel suo JSON `cond`, quindi senza cambiare le tabelle:
  - `once: true`: in `_claim`, appena la regola parte, viene chiusa (`enabled=0`) prima che un altro evento la
    rifaccia partire;
  - `until: "AAAA-MM-GG"`: `Triggers.list(enabled_only=True)` salta le regole con il «fino al» passato nel fuso
    dell'utente (`expired`).
- `describe` aggiunge «(una volta sola, fino al 16/12)», visibile nella card, in `trigger_list` e in
  Impostazioni › Autonomia.
- `Triggers.cleanup()` cancella le regole finite da più di 7 giorni. Gira dentro `tick`, ogni 6 ore circa.
- `trigger_create(una_volta, fino_al)`: la data non può essere nel passato. La card dice «Una volta sola: poi si
  chiude da sola» oppure «Vale per sempre, finché non la togli». La descrizione del tool spiega al modello che un
  promemoria legato a un giorno non è per sempre e che, nel dubbio, va chiesto.
- `trigger_change(trigger_id, enabled, una_volta, fino_al)`:
  - **Restringe** una regola senza card, con `set_limits`: il «fino al» si può solo anticipare, mai allungare.
  - Elimina, sospende o riattiva, come prima.
  - Cambiare luogo, orario o testo richiede invece una nuova regola (con la card).

### Avvisi che Alfred ricorda (`service.notify_rule`)

`Triggers._fire` chiama `notify_rule` (collegato in `rest_new.py`) per le regole con azione notify:
- push e messaggio in chat come prima, più il pulsante **«Non serve più»**, che manda «Elimina la regola n° N
  «…»: non serve più». Non compare sulle regole «una volta sola», che sono già chiuse;
- **nella cronologia** (`graph.aupdate_state`, stesso id del messaggio all'app, come il briefing) entra
  «[Avviso della regola n° N «nome»] testo». Così «questo promemoria è sbagliato» si collega alla regola giusta.

### Istruzioni e smistamento

- **SKILL di Alfred e dell'Agenda:**
  - durata del promemoria (`una_volta`, `fino_al`; nel dubbio «solo oggi o ogni volta?»);
  - come correggersi: `trigger_change` con il numero preso dall'avviso, risposta in una frase, senza conferma
    perché togliere una regola è sicuro.
- **`routing_cues.ALFRED_OWN`:** «elimina/togli/cancella la regola», «regola n° 12», «il promemoria… sbagliato /
  non serve / era solo…» vanno ad Alfred, che ha gli strumenti delle regole.

### Cosa non ho fatto

Nella proposta c'era anche una lezione della revisione notturna per l'esperto che aveva creato la regola. Non
serve: la regola ora sta nella descrizione del tool e nelle SKILL, e una lezione per ogni episodio la
ripeterebbe. Inoltre la revisione legge solo le risposte delle ultime 24 ore, e la regola era stata creata il
giorno prima.

## La regola di Ikea già creata

Dopo il deploy, al prossimo avviso basta toccare **«Non serve più»**. Oppure, subito: «elimina la regola di Ikea»,
o Impostazioni › Autonomia › Regole.

## Test

`alfred-backend/tests/test_rule_limits.py`:
- una volta sola → parte una volta e si chiude;
- «fino al» passato → non parte, oggi sì;
- `set_limits` restringe soltanto;
- pulizia dopo 7 giorni;
- descrizione con i limiti;
- tool `trigger_create` e `trigger_change` con i limiti;
- l'avviso entra in cronologia con il numero e con «Non serve più».
