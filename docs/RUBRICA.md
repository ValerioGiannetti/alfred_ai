# Rubrica del telefono

Con la rubrica Alfred può:
- trovare un recapito: «scrivi a Marco», «qual è il numero del dottore»;
- chiamare qualcuno o mandargli un messaggio WhatsApp o SMS, sempre con la tua conferma;
- ricordarti i compleanni salvati in rubrica.

Si accende nell'app Android in **Impostazioni → Rubrica → «Rubrica per Alfred»**, che chiede il permesso Contatti.
È spenta finché non la accendi.

## La regola: la rubrica intera resta sul telefono

| Cosa | Dove va | Quando |
|---|---|---|
| Un contatto (nome, numeri, email) | al modello di **quel** turno, non salvato sul server | solo quando chiedi di qualcuno |
| Nome e data dei compleanni | database del server (`contact_birthdays`) | una volta al giorno, alla connessione |
| Tutto il resto della rubrica | **non lascia mai il telefono** | mai |

Se spegni la rubrica, l'app chiede al server di cancellare i compleanni. Se in quel momento non c'è connessione, lo
fa alla connessione successiva.

## Come funziona

### Ricerca di un contatto
1. Chiedi «manda un WhatsApp a Giulia che arrivo tardi». Il router lo manda a **Comunicazioni**.
2. Comunicazioni usa `cerca_contatto("Giulia")`. Il server manda al tuo telefono `contacts.lookup {reqId, query}`.
3. Il telefono cerca in rubrica (`PhoneContacts.search`). Trova i nomi che contengono tutte le parole, senza badare
   ad accenti e maiuscole: prima quelli che iniziano così, poi i preferiti. Risponde con
   `contacts.result {reqId, matches}`, al massimo 5 contatti.
4. Se trova più persone e non è chiaro quale, Alfred te lo chiede.

**Casi limite**
- **Telefono non collegato:** se l'app è chiusa, o se scrivi dall'app desktop, il server non trova un telefono
  connesso del tuo utente. Il tool lo dice e Alfred ti chiede il recapito.
- **Rubrica spenta o permesso negato:** il telefono risponde `error: "off"` e Alfred ti dice dove accenderla.
- **Nessuna risposta in 8 secondi:** Alfred ti chiede il recapito.
- **Nessuno può leggere la rubrica di un altro:** il server accetta la risposta solo dalla connessione dello
  **stesso utente** che ha fatto la richiesta.

### Chiamare e scrivere
- `proponi_chiamata(numero, nome)` e `proponi_messaggio(numero, nome, testo, app=whatsapp|sms)` mostrano la solita
  card di conferma (`phone.call`, `phone.message`).
- Dopo il sì l'app apre subito:
  - il **telefono** con il numero pronto (`ACTION_DIAL`: non serve il permesso di chiamare);
  - **WhatsApp** (`wa.me`) con il testo già scritto. Senza prefisso internazionale si assume l'Italia (+39);
  - gli **SMS** con il testo già scritto.
- L'ultimo tocco («chiama», «invia») resta tuo.
- Queste due azioni **non si possono autorizzare in modo permanente**, perché non sono tra i tipi di `autonomy.py`.
- Per le email, il recapito trovato va a `propose_email` come prima.

### Compleanni
- **Dal telefono:** l'app legge i compleanni salvati nei contatti (tipo *Compleanno*, con o senza anno) e li manda
  con `contacts.sync`.
- **Nel quadro della giornata e nel briefing:** compare «Compleanno oggi: Luca (36 anni) (dalla rubrica)».
- **Il Consigliere:** se non c'è già un compleanno in agenda, propone «Oggi compie gli anni Luca: preparo gli
  auguri?».
- **Su richiesta:** «chi compie gli anni questo mese?» usa `compleanni_rubrica`.
- Chi è nato il 29 febbraio viene ricordato il 28 negli anni non bisestili.

## File
**Backend**
- `alfred_agents/contacts.py`: `Contacts` (ricerca sul telefono, compleanni) e i tool `cerca_contatto`,
  `compleanni_rubrica`, `proponi_chiamata`, `proponi_messaggio`.
- `protocol.py`: `contacts.lookup`, `contacts.result`, `contacts.sync`.
- `service.py`: `on_contacts`.
- `overview.py`: compleanni nel quadro e nel segnale `birthday`.
- `tools.py`: i tool sono dati all'agente Comunicazioni.
- `routing_cues.py`: «chiama…», «whatsapp», «sms», «rubrica», «numero di…», «compie gli anni».
- `skills/comunicazioni/SKILL.md`: la procedura per l'agente.

**Android**
- `contacts/PhoneContacts.kt`: ricerca e compleanni.
- `AlfredRepository.kt`: risponde alle ricerche, sincronizza e cancella i compleanni.
- `SettingsScreen.kt`: sezione Rubrica.
- `ActionDialog.kt`: dopo la conferma apre telefono, WhatsApp o SMS.
- Manifest: `READ_CONTACTS`.

**Test:** `tests/test_contacts.py`.
- La ricerca passa dal telefono e non lascia richieste in sospeso.
- Rubrica spenta, telefono muto, solo desktop collegato: Alfred lo dice.
- La risposta di un altro utente viene ignorata.
- Compleanni, età, 29 febbraio, quadro e Consigliere.
- Chiamata, WhatsApp e SMS solo dopo la conferma, con l'indirizzo giusto per l'app.
- Le due azioni non sono autorizzabili.

## Più avanti
- **Google Contatti (sola lettura):** funzionerebbe anche dall'app desktop. Richiede il permesso in più e la
  riconnessione di Google.
- **Nomi dei mittenti delle email:** riconoscerli dalla rubrica, con la stessa regola di un contatto per volta.
