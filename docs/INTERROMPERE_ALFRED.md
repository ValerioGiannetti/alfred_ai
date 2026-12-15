# Interrompere Alfred mentre parla (barge-in)

Mentre Alfred legge una risposta ad alta voce puoi interromperlo:

| Dici | Cosa succede |
|---|---|
| **«Alfred»** | smette di parlare, fa il beep e ti ascolta subito (nuova domanda) |
| **«stop»** | smette di parlare e torna ad aspettare «Alfred» |

**«basta» e «zitto».** Funzionano solo se manca il modello inglese della parola d'attivazione. Di solito c'è, e
quel modello conosce «alfred» e «stop» ma non le parole italiane.

**Si spegne** in Impostazioni → voce → **«Interrompi Alfred mentre parla»**, acceso di default. Se il microfono
sente la voce di Alfred e si interrompe da solo, spegnilo.

## Come funziona (`Alfred-android/…/voice/`)

**Prima.** Quando il TTS cominciava a parlare, `onTtsSpeaking(true)` metteva in pausa il riconoscimento, e non
c'era modo di fermare Alfred.

**Ora**, con l'interruttore acceso e il servizio in attesa di «Alfred»:

```
TTS comincia → onTtsSpeaking(true) → startBargeIn()
  1. microfono TeeMicStream(echoCancel = true):
       sorgente VOICE_COMMUNICATION + AcousticEchoCanceler + NoiseSuppressor
       → il telefono toglie dal microfono il suono che esce dall'altoparlante
  2. riconoscitore Vosk sul modello della parola d'attivazione, con una grammatica minima:
       ["alfred", "stop", "[unk]"]  (con il modello italiano anche "basta", "zitto")
       poche parole possibili = meno errori; tutto il resto finisce in [unk]
Risultato → handleResult → checkBarge(json)
  - una sola parola tra quelle ammesse, con confidenza ≥ la soglia della parola d'attivazione
  - se la verifica della voce è attiva: deve essere la TUA voce (impronta di «Alfred»),
    così la voce di Alfred dall'altoparlante non può fermarlo da sola
  → onBarge(parola): ferma il TTS, dimentica le risposte in coda,
      «alfred» → startCommand (beep e ascolto)    «stop» → startWake
TTS finisce → onTtsSpeaking(false) → dopo 0,6 s (la voce di Android segnala la fine a ogni frase) → startWake
```

- **`startCommand` chiude il barge-in**, così la conversazione continua (il «seguito») parte normalmente.
- **Se il microfono con cancellazione dell'eco non si apre**, si torna alla pausa di prima.

## Limiti

- **Dipende dalla cancellazione dell'eco del telefono.** Funziona bene con le cuffie o a volume medio; con
  l'altoparlante a tutto volume potrebbe non sentirti.
- **Non vale per il saluto** («Ciao, come posso aiutarti?»): è corto e subito dopo si apre comunque il microfono.

## File

- `voice/AlfredListenerService.kt`: `onTtsSpeaking`, `startBargeIn`, `checkBarge`, `onBarge`, e le grammatiche
  `BARGE_GRAMMAR_*`.
- `voice/CloudStt.kt`: `TeeMicStream(echoCancel)`, con sorgente «chiamata», eco e rumore.
- `data/SettingsRepository.kt` (`bargeIn`), `ui/MainViewModel.kt`, `ui/screens/SettingsScreen.kt`: l'interruttore.

Solo l'app Android: il backend non cambia, quindi la guida passo passo del backend resta com'è.
