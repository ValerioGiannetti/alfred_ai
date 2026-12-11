# Voce: «Signore, come posso aiutarla?» e conversazione continua

Il codice scritto per due richieste: il saluto a voce deve avere il carattere di Alfred, e la conversazione deve
continuare senza ridire «Alfred» a ogni domanda.

## 1. Il saluto (app Android)

**Prima.** `AlfredTts.greeting(name)` diceva «Ciao Valerio, come posso aiutarti?».

**Ora.** `AlfredTts.greeting(name, addressAs)` usa la nuova impostazione **Come ti chiama**, in Impostazioni →
Voce di Alfred:

| `addressAs` | Saluto | Congedo (`goodbye`) |
|---|---|---|
| `signore` (predefinito) | «Signore, come posso aiutarla?» | «Prego, signore.» |
| `signora` | «Signora, come posso aiutarla?» | «Prego, signora.» |
| `nome` (ragazzi di casa) | «Dimmi, Luca. Come posso aiutarti?» | «Va bene, a dopo.» |

L'impostazione si salva in DataStore (`address_as`, campo `AppSettings.addressAs`). Il saluto si sente con il
pulsante ▶ della voce e nell'anteprima del profilo. Anche l'avviso «app bloccata» passa al Lei.

Il testo delle risposte lo decide invece il server, con la riga «Come rivolgerti» presa dal profilo (vedi
`docs/SCHEDA_E_TONO.md`). Così saluto e risposte parlano allo stesso modo.

## 2. Conversazione continua (app Android, `AlfredListenerService`)

**Prima.** Dopo ogni comando il servizio tornava in modalità WAKE e aspettava di nuovo «Alfred».

**Ora** c'è un terzo passaggio, il **seguito**:

```
WAKE ── "Alfred" ──▶ saluto ──▶ COMMAND ──▶ invio ──▶ WAKE
                                                       │  arriva la risposta: il TTS la legge
                                                       ▼
                      COMMAND (seguito, niente saluto, beep leggero, 6 s)
                         ├─ parli ─────────────▶ invio ──▶ WAKE ──▶ risposta ──▶ seguito di nuovo…
                         ├─ "grazie", "basta così" ──▶ «Prego, signore.» ──▶ WAKE
                         ├─ "Alfred" ───────────▶ saluto e ascolto normale
                         └─ silenzio per 6 s ────▶ WAKE (si torna ad aspettare "Alfred")
```

Come funziona:
- **Fine della risposta.** Ogni risposta a voce letta dal TTS ha un id, salvato in `replyIds`. Quando il TTS
  chiude l'ultima (`onUtteranceDone`), `scheduleFollowUp()` aspetta 400 ms (`FOLLOW_UP_GRACE_MS`): se intanto
  arriva un'altra risposta, perché hanno parlato più esperti, aspetta anche quella.
- **Apertura del seguito.** Se Alfred stava aspettando «Alfred» (modo WAKE), parte
  `startCommand(greet = false, isFollowUp = true)`: niente saluto, un beep leggero e la notifica «Continui pure…».
- **Tempi.** Hai 6 secondi per cominciare a parlare (`FOLLOW_UP_TIMEOUT_MS`). Appena il riconoscimento sente
  parole (primo risultato parziale), il tempo si allunga a 15 secondi per finire la frase (`COMMAND_SPEECH_MS`).
  Vale anche per il comando normale, che prima tagliava le frasi lunghe a 8 secondi.
- **Frasi di chiusura.** Nel seguito, le frasi in `CLOSING` (grazie, grazie mille, basta così, niente, è tutto,
  va bene grazie, no grazie, stop…) non vanno ad Alfred: lui risponde con il congedo e torna ad aspettare
  «Alfred».
- **Quando non si attiva.** Solo con «Conversazione continua» accesa (predefinita, `voice_follow_up`) e con
  l'ascolto sempre attivo: con il solo pulsante il servizio si spegne dopo il comando.
- **Verifica della voce.** Se è attiva, i comandi del seguito passano dallo stesso controllo sull'impronta
  delle frasi (`checkCommandSpeaker`). Le frasi più corte di un secondo vengono accettate come oggi: il seguito
  dura pochi secondi e parte subito dopo una tua domanda.

## 3. Risposte parlate più naturali (backend, `service._context`)

Ai messaggi vocali il contesto ora dice anche:
- è una conversazione parlata che continua: tono naturale, niente saluti a ogni risposta, niente «posso fare
  altro?» in chiusura;
- notizie ed elenchi lunghi: le 3 più importanti, una frase ciascuna, poi l'offerta di approfondirne una;
- domande che dipendono dalla risposta prima («e domani?», «la seconda») si collegano alla cronologia, che è già
  la stessa della chat.

Esempio:
1. «Alfred» → «Signore, come posso aiutarla?»
2. «Le ultime notizie» → tre notizie, poi «Vuole che approfondisca una?»
3. Senza ridire Alfred: «La seconda» → il dettaglio della seconda notizia.
4. «Grazie» → «Prego, signore.»
