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

## Voce più naturale (1): trascrizione precisa, risposta parlata breve, «un momento»

Prima: Vosk trascriveva il comando sul telefono (sbaglia parecchio in italiano), Alfred leggeva la risposta
**intera** e, se ci metteva un po', restava muto.

### Trascrizione precisa — `alfred_agents/voice.py`, `Alfred-android/.../voice/CloudStt.kt`
- Dopo «Alfred», nel comando il telefono usa un suo microfono (`TeeMicStream`) da cui legge Vosk tramite
  `SpeechStreamService`. **Vosk continua** a decidere quando hai finito di parlare e a controllare che sia la tua
  voce. Intanto l'audio (PCM 16 kHz mono) resta in memoria.
- A fine comando l'audio va a `POST /voice/transcribe` (solo con il token della famiglia). Il server lo manda a
  **Whisper di Groq** (`whisper-large-v3-turbo`, italiano, con le parole della casa come suggerimento) e
  restituisce il testo.
- Se il server non risponde entro 4,5 secondi, o la rete manca, si usa il testo di Vosk: il comando non si perde.
- Le frasi che Whisper a volte inventa sul silenzio («Sottotitoli…», «Grazie per la visione») si scartano.
- L'audio non viene salvato da nessuna parte: va a Groq e torna solo il testo.
- Si spegne dall'app: Impostazioni → Voce di Alfred → **Trascrizione precisa**. Sul server: `VOICE_STT=off`.
  `GROQ_STT_MODEL` cambia il modello.

### Risposta parlata breve — `voice.spoken_text`
- Per i messaggi vocali il server aggiunge alla risposta il campo `speak`: la versione da leggere ad alta voce.
  Toglie titoli, elenchi, simboli, link e codice e tiene le prime frasi fino a 300 caratteri, poi aggiunge «Le ho
  messo il resto in chat.».
- In chat resta il testo intero. Non c'è nessuna chiamata al modello in più, quindi nessuna attesa.

### «Un momento, signore»
Se dopo un comando vocale la risposta non arriva entro 1,8 secondi, Alfred dice una frase breve («Un momento,
signore», «Subito, signore», «Ci guardo, signore»; con il tu: «Un attimo»). Così sai che ha capito. Poi legge la
risposta.

### Test
`alfred-backend/tests/test_voice_server.py`:
- versione parlata pulita e breve;
- frasi inventate da Whisper scartate;
- WAV corretto;
- richiesta a Groq (modello, lingua, chiave);
- endpoint solo con il token, con i limiti di dimensione e l'interruttore;
- la risposta a un messaggio vocale ha `speak`, quella a un messaggio scritto no.

La parte Android si prova sul telefono. Nel Logcat, con il tag `AlfredVoice`, compare la riga
«Comando: Vosk «…» · server «…»», utile per confrontare le due trascrizioni.

## Voce più naturale (2): voce di Google generata dal server, frase per frase

### Server — `alfred_agents/tts.py`, `POST /voice/tts`, `GET /voice/tts/info`
- `GoogleTTS.synth(text, voice, rate)` restituisce l'MP3 di **una frase** con Google Cloud Text-to-Speech, voce
  **Chirp 3 HD** italiana (predefinita `it-IT-Chirp3-HD-Charon`, maschile). La voce si cambia con
  `GOOGLE_TTS_VOICE`, oppure dall'app.
- **Accesso** (uno dei due):
  - `GOOGLE_TTS_API_KEY`: una chiave API del progetto Google con la sola «Cloud Text-to-Speech API»;
  - in mancanza, l'account di servizio di Firebase già configurato (`FIREBASE_SERVICE_ACCOUNT`), con l'ambito
    `cloud-platform` (`fcm.FcmSender.scope`).
- **Cache** su disco in `tts_cache/`: le frasi ripetute (saluto, «un momento, signore») non si pagano due volte.
  Al massimo `TTS_CACHE_MB` (200 MB); quando si supera, si tolgono prima i file usati meno di recente.
- **Costi**: i caratteri si contano per mese in `tts_usage.json`. Oltre `TTS_MONTHLY_CHARS` (900.000) il server
  risponde 429 e il telefono usa la voce di Android fino al mese dopo. `GET /voice/tts/info` mostra voce, voci
  disponibili e consumi del mese.
- **Errori**: Google che rifiuta (API non abilitata, chiave sbagliata) → 502; voce non configurata → 503; sempre
  solo con il token della famiglia. `VOICE_TTS=off` spegne la voce del server.

### App — `voice/AlfredTts.kt`
- `speak()` con la voce del server attiva:
  - divide il testo in frasi; la prima resta da sola, così arriva prima, le successive si raggruppano;
  - le chiede tutte subito al server, in parallelo;
  - **suona la prima appena arriva**, mentre le altre si scaricano;
  - avvisa di inizio e fine come prima, così il microfono si ferma mentre parla e la conversazione continua
    funziona uguale.
- **Mai muto**: se una frase non arriva (rete, 429, 502), il resto e la coda vanno alla voce di Android, e per 5
  minuti non si riprova il server.
- **Impostazioni → Voce di Alfred**:
  - «Voce naturale», acceso di default;
  - 7 voci da scegliere (4 maschili, 3 femminili): toccandone una la si sente;
  - le voci del telefono restano come riserva.

Il testo non comincia ad arrivare prima che Alfred abbia finito di pensare: la risposta si genera ancora tutta
insieme. Quello che cambia è che la voce parte appena è pronta la prima frase, invece di aspettare tutto l'audio.

### Da fare una volta
1. Google Cloud Console (stesso progetto di Firebase) → API e servizi → Libreria → **Cloud Text-to-Speech API**
   → Abilita. Serve la fatturazione attiva sul progetto; le voci Chirp 3 HD hanno una quota gratuita mensile.
2. Scegli uno dei due accessi:
   - **niente**: se `FIREBASE_SERVICE_ACCOUNT` è già nel `.env`, usa quello;
   - oppure Credenziali → Crea credenziali → Chiave API, con «Limita chiave» alla sola Cloud Text-to-Speech API,
     e nel `.env` `GOOGLE_TTS_API_KEY=…`.
3. `docker compose up -d alfred`, poi nell'app tocca una voce in Impostazioni → Voce di Alfred.

### Test
`alfred-backend/tests/test_tts.py`:
- sintesi con voce e velocità;
- la cache evita una seconda chiamata;
- una voce non valida torna a quella predefinita;
- limite mensile, con le frasi in cache ancora disponibili;
- cache limitata;
- account di servizio;
- endpoint: token, 400, 429, 503, 502 e informazioni.
