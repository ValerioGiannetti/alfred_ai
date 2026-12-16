# Foto in chat («Alfred, cos'è questo?») e PDF scansionati

## Cosa puoi fare

In chat c'è il pulsante **📷**: scatti una foto o la scegli dalla galleria, scrivi o detti la domanda e invii. Per
esempio:
- «cos'è questa pianta e perché ha le foglie gialle?»
- «come compilo questo modulo?»
- «cosa vuol dire questo errore della caldaia?»
- «questa etichetta: è adatta a chi è celiaco?»

Senza domanda vale «Cos'è questo?».

Inoltre i **PDF scansionati** su Drive, che prima non si leggevano, ora si leggono:
- quelli in *Alfred › Biblioteca* entrano nella ricerca;
- quelli in *Alfred › Da analizzare* si possono analizzare come gli altri.

## Come funziona

```
App: 📷 → foto ridotta a ~1024 px, JPEG < 400 KB → chat.message {text, image (base64), mime}
Server: service.on_chat
  1. PhotoReader.describe(foto, domanda)          ← modello di visione di Groq (GROQ_VISION_MODEL, lo stesso del cibo)
     descrizione in italiano + TESTO visibile trascritto parola per parola; niente nomi di persone
  2. attach_description: «domanda\n\n[Foto allegata dall'utente. Descrizione …]»
  3. da qui è un messaggio normale: router → esperto giusto (modulo → Pratiche, guasto → Casa/Officina,
     etichetta → Nutrizione, pianta → Casa…) → risposta
```

- **La foto non viene salvata.** In cronologia resta solo la descrizione. Quando l'app ricarica la chat, il tuo
  messaggio mostra la domanda e «📷 Foto».
- **Se il modello di visione non risponde,** Alfred lo dice («non riesco a guardare la foto adesso…») invece di
  inventare.
- **Le foto del corpo non passano di qui:** restano sul server (scansione del corpo).

### PDF scansionati (`drive_docs.py` → `photo.py · ocr_pdf`)

Quando un PDF non ha testo:
1. `pypdfium2` trasforma le pagine in immagini (circa 1600 px);
2. il modello di visione le trascrive, 3 alla volta, fino a 30 pagine;
3. nella descrizione del file si legge «PDF scansionato, letto con il riconoscimento del testo (N pagine)».

Se il riconoscimento non è disponibile resta l'errore di prima, con il consiglio di aprire il file con «Apri con →
Documenti Google».

## File

**Backend**
- `alfred_agents/photo.py`: `PhotoReader` (`describe`, `ocr_pdf`) e `attach_description`.
- `service.py`:
  - `on_chat` accetta `image`;
  - `on_chat_history` mostra «📷 Foto» al posto della descrizione.
- `drive_docs.py · read`: se il PDF è una scansione, lo legge con `ocr_pdf`.
- `rest_new.py`: crea `svc.photo` (con `GROQ_API_KEY`) e lo passa a `drive_docs`.
- `requirements.txt`: `pypdfium2`.

**Android**
- `ChatPayload`: `image`, `mime`.
- `ChatMessage`: `image` (anteprima locale).
- `AlfredRepository.sendChat(text, image)`.
- `ChatScreen`: pulsante 📷 (fotocamera o galleria), anteprima con «Togli», la foto nel fumetto.

**Test** (`tests/test_photo.py`):
- la descrizione contiene la domanda e l'immagine, e il «ragionamento» del modello viene tolto;
- formato non valido;
- modello non raggiungibile;
- il messaggio per gli esperti;
- un PDF di due pagine letto pagina per pagina.
