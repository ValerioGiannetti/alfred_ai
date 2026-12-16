# Card da confermare che non si perdono

## Il problema

Le card di conferma (lezioni della revisione notturna, correzioni dello smistamento, email, agenda…) a volte
«non si aprivano» toccando la notifica. Le cause erano tre:

1. **Un solo posto nell'app.** `AlfredRepository` teneva una sola card (`_action`). Di notte la revisione ne
   manda diverse una dopo l'altra: ognuna sovrascriveva la precedente e restava visibile solo l'ultima.
2. **Android chiude l'app.** Se il processo viene chiuso, la card ricevuta in memoria sparisce. Il server non la
   rimandava, quindi toccando la notifica si apriva la chat senza card.
3. **Riavvio del server.** Le card in attesa vivono solo nella memoria del server (`ActionManager`). Con un
   deploy o un riavvio si perdevano, anche se la lezione era ancora «proposta» nel database.

## La soluzione

### Server

- `actions.py`
  - `PendingAction.ref`: dice che cosa decide la card (per le lezioni `"lesson:<id>"`).
  - `ActionManager.open_for(owner)`: le card non scadute e non decise di un utente, prima quelle che scadono
    prima.
  - `ActionManager.drop_ref(owner, ref)`: toglie le card di quel riferimento (deciso altrove) e ne ritorna gli id.
- `assistant_tools._propose(..., ref=None)`: passa il riferimento a `ActionManager.propose`.
- `review.propose_lesson`: crea la card con `ref="lesson:<id>"`. `review.lessons` ora chiama «Smistamento» le
  lezioni del router.
- `service.restore_cards(conn)`, chiamato in background da `on_connect`:
  1. per gli amministratori (o tutti, se non ce ne sono) cerca le lezioni «proposte» che non hanno una card
     aperta e la ricrea con `propose_lesson` (massimo 10 per volta, valide 24 ore);
  2. manda alla connessione tutte le card aperte dell'utente.
- `service.on_autonomy`, messaggio `lesson.update`: oltre a `reject` e `forget` ora accetta `approve`. Dopo la
  decisione toglie la card della stessa lezione (`drop_ref`) e manda `action.result` «cancelled» a tutti i
  dispositivi dell'utente, così la card sparisce anche lì.

Le card non diventano persistenti: dopo un riavvio tornano solo quelle delle lezioni, perché le lezioni stanno
nel database. Email, agenda e simili scadono in 10 minuti e vanno richieste di nuovo, come prima.

### App Android

- `AlfredRepository`
  - `actionQueue`: le card arrivate mentre un'altra è aperta aspettano in coda; `actionWaiting` dice quante.
  - `enqueueAction`: scarta i doppioni (il server le rimanda a ogni collegamento).
  - `nextAction`: chiusa una card (Annulla, OK dopo l'esito, chiusura) apre la prossima non scaduta.
  - `onActionResult`: l'esito della card aperta si mostra; quello di una card in coda la toglie dalla coda.
- `ActionFlowDialog(waiting = …)`: in alto mostra «Revisione · 1 di 3».
- Toccare la notifica apre Alfred: se il processo era vivo la card è già in coda; se Android l'aveva chiuso, la
  rimanda il server appena l'app si ricollega.
- Impostazioni › Autonomia › Revisione notturna: accanto a ogni lezione «da approvare» ci sono **Approva** e
  **Scarta**; per quelle attive resta **Togli**.

## Test

`alfred-backend/tests/test_card_in_coda.py`:
- `open_for` restituisce solo le card dell'utente, valide, in ordine di scadenza;
- `drop_ref` toglie solo la card di quel riferimento;
- `restore_cards` rimanda le card aperte;
- `restore_cards` ricrea solo le card delle lezioni che l'hanno persa;
- chi non è amministratore non riceve le card delle lezioni.
