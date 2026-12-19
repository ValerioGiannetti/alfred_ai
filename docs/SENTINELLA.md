# La Sentinella: chi entra nel server e cosa cambia

## A cosa serve

L'esperto DevOps sorvegliava già container, risorse, certificati, errori nei log, richieste respinte da Caddy e
chiavi esposte. Mancava la domanda più importante: **qualcuno è entrato nel server?**

La Sentinella risponde a questa domanda. Guarda:
- gli accessi SSH;
- `sudo` e `su`;
- i file critici;
- gli utenti nuovi;
- le porte in ascolto;
- i container.

Quando trova qualcosa avvisa gli amministratori (`DEVOPS_ADMINS`) con una notifica e un messaggio in chat che ha
due pulsanti, **«Sono io»** e **«Non sono io»**. Sorveglia **tutto il server**, quindi anche `trader` e
`practiko`, ma non li modifica.

## Come è fatta

```
 HOST (root, sola lettura)                          CONTAINER DI ALFRED
 ┌─────────────────────────────┐   HTTPS + token    ┌──────────────────────────────────────┐
 │ alfred-sentinella (systemd) │ ─────────────────► │ POST /security/events                │
 │  journal/auth.log, file,    │  eventi + battito  │  security.py · Security.ingest       │
 │  /etc/passwd, /proc/net,    │                    │   ├ allarme? → push + chat           │
 │  rkhunter (settimanale)     │                    │   │   «Sono io» / «Non sono io»      │
 └─────────────────────────────┘                    │   └ registro, riassunto, briefing    │
                                                    │  Security.tick (ogni minuto):        │
                                                    │   battito fermo? container nuovi?    │
                                                    └──────────────────────────────────────┘
```

- **La Sentinella sta sull'host, non nel container di Alfred.** Ha bisogno di leggere i log di sistema e i file di
  root.
- **Non agisce mai.** Non blocca e non spegne niente: manda solo eventi.
- **Alfred non può darle ordini.** Se qualcuno violasse Alfred, attraverso di lei non otterrebbe niente sull'host.
- **Il servizio systemd è chiuso** (`ProtectSystem=strict`): può scrivere solo il proprio stato in
  `/var/lib/alfred-sentinella`. Memoria e CPU sono limitate.
- **Il token è separato.** Ha un token suo (`SENTINEL_TOKEN`), diverso da quelli degli utenti, che Alfred confronta
  a tempo costante. Senza token l'endpoint non esiste.

## La Sentinella (`alfred-backend/sentinel/sentinella.py`)

Usa solo la libreria standard di Python, quindi sull'host non serve installare niente. Ogni 60 secondi fa questi
controlli:

| Controllo | Come | Evento |
|---|---|---|
| Accessi SSH riusciti | journal (`journalctl`, posizione salvata con il cursore) o `/var/log/auth.log` | `ssh_login` con utente, IP, metodo e impronta della chiave |
| Tentativi falliti | stesse righe | **solo contati** (`stats`), per il riassunto: non sono violazioni |
| `sudo`, `su` | stesse righe | `sudo` (con il comando), `su` |
| File critici | hash SHA-256 a confronto con la fotografia | `file_changed`: per `authorized_keys` le **impronte** delle chiavi aggiunte o tolte, mai la chiave; per i file con segreti solo «modificato» |
| Utenti | `/etc/passwd` | `user_added`, `root_account` (UID 0 diverso da root) |
| Porte in ascolto | `/proc/net/tcp*`, `udp*` | `port_new` |
| rkhunter (se installato) | una volta a settimana | `rkhunter` con gli avvisi |

**File sorvegliati:**
- `passwd`, `group`, `shadow`, `sudoers` e `sudoers.d`;
- la configurazione SSH e tutti gli `authorized_keys`;
- crontab e `cron.d`;
- `ld.so.preload`;
- i servizi e i timer di systemd;
- `rc.local`, `profile.d`, i PAM di sshd e sudo, `/etc/hosts`;
- in più, i file indicati in `WATCH_EXTRA`, per esempio i docker-compose dei progetti.

**Come funziona un giro:**
- **Primo avvio:** fa solo la **fotografia** e non manda allarmi. Arriva un solo messaggio, «🛡️ Sentinella attiva».
- **Ogni giro:** gli eventi partono insieme al **battito**. Se Alfred non risponde restano in coda, fino a 500, e
  vengono riconsegnati al giro dopo.

## In Alfred (`alfred-backend/alfred_agents/security.py`)

- **`handle_events`** controlla il token e la dimensione (massimo 2 MB), poi passa a `Security.ingest`.
- **`Security.ingest`** salva gli eventi in `security_events` e decide cosa è un **allarme**:
  - **accesso SSH**: è un allarme se né la chiave né l'IP sono tra i conosciuti;
  - **`sudo`/`su`**: è un allarme se l'utente non è conosciuto;
  - **porta nuova**: è un allarme se non è conosciuta;
  - **file modificati, utenti nuovi, account root, rkhunter**: sono sempre un allarme.

  I tentativi falliti vanno in `security_days`, il conteggio per giorno.
- **`alert`** manda un unico messaggio per tutti gli allarmi di un giro, con i numeri degli eventi e due pulsanti:
  - **«Sono io»** → in chat parte «Sono stato io: eventi di sicurezza n° …» → tool `sicurezza_sono_io`. Chiavi, IP,
    utenti sudo, porte e immagini diventano **conosciuti**, e la volta dopo non c'è più l'allarme;
  - **«Non sono io»** → parte «Non sono stato io: … Cosa devo fare?» → tool `sicurezza_non_sono_io`, che dà la lista
    delle cose da fare per quel tipo di evento (`CHECKLIST`), più i passi generali. Alfred non agisce da solo.
- **`tick`**, ogni minuto, fa due controlli:
  - **battito**: se la Sentinella tace da 10 minuti, allarme «la sentinella tace». Chi diventa root spesso prova a
    spegnerla. Quando torna, arriva «di nuovo attiva»;
  - **container**, attraverso il proxy Docker di DevOps: segnala immagini mai viste, container privilegiati o con il
    socket di Docker. La prima volta registra le immagini presenti senza avvisare. Il proxy di DevOps, che usa il
    socket per mestiere, è escluso.
- **`briefing`**, solo per gli amministratori. Esempio: «Sicurezza del server: sentinella attiva, 2 accessi SSH,
  nessun allarme aperto, 1.240 tentativi respinti oggi». Le date seguono il fuso di casa (`ALFRED_TZ`).
- **Tool di DevOps:**
  - `sicurezza_stato`;
  - `sicurezza_sono_io`;
  - `sicurezza_non_sono_io`;
  - `sicurezza_conosciuti`;
  - `sicurezza_dimentica`.
- **Routing:** frasi come «eventi di sicurezza», «sentinella», «qualcuno è entrato nel server», «accessi ssh» vanno
  a DevOps (`routing_cues.py`).

## I pulsanti nelle app

Le proposte (`suggestion`) possono avere un secondo pulsante che **invia un testo** invece di limitarsi a scartare
la proposta. I campi sono `decline` e `declineLabel`:
- in Android: `Protocol.kt · Suggestion`, `AlfredRepository.answerSuggestion`, `ChatScreen`;
- in Windows: `alfred_state.dart · answerSuggestion`, `chat_screen.dart`.

Le proposte che già esistevano non cambiano: senza `decline`, il secondo pulsante resta «No grazie».

## Installazione sul server

Dalla cartella del repo sul server:
```bash
sudo bash alfred-backend/sentinel/install.sh --url https://alfred-ai-be.duckdns.org \
     --alfred-env /opt/alfred_ai/.env --watch /opt/alfred_ai/docker-compose.yml
cd /opt/alfred_ai && docker compose up -d        # Alfred rilegge il .env con SENTINEL_TOKEN
```

Lo script fa quattro cose:
1. copia il programma in `/opt/alfred-sentinella` e crea il servizio `alfred-sentinella`;
2. alla prima installazione genera il token e lo scrive in `/etc/alfred-sentinella.env`, con permessi 600, e nel
   `.env` di Alfred. **Il token non viene mai stampato**;
3. chiede se attivare `LogLevel VERBOSE` in SSH, che serve per avere l'impronta della chiave negli accessi.
   Controlla la configurazione con `sshd -t` prima di ricaricare: se non passa, annulla la modifica;
4. avvia il servizio.

**Caddy deve lasciar passare `/security/events`.** Se il tuo Caddyfile inoltra ad Alfred tutti gli indirizzi
(come `deploy/Caddyfile`), non devi fare niente. Se invece elenca solo alcuni percorsi (come
`deploy/Caddyfile.alfred`), aggiungi `/security/events` alla riga `@alfred path …` e ricarica Caddy. Se dopo
l'installazione non arriva «Sentinella attiva», controlla con `journalctl -u alfred-sentinella` se compare
«invio non riuscito».

Rilanciare lo script aggiorna solo il programma e lascia com'è la configurazione.

Entro un paio di minuti arriva «🛡️ Sentinella attiva». Il **primo accesso SSH** dopo l'installazione darà un
allarme: rispondi «Sono io» e da lì in poi la tua chiave è conosciuta. Lo stesso vale per la **chiave di deploy di
GitHub Actions** al primo deploy.

**Facoltativo:** `sudo apt install rkhunter` per la scansione settimanale dei rootkit. Comandi utili:
- `journalctl -u alfred-sentinella -f` mostra cosa fa la Sentinella;
- `sudo systemctl status alfred-sentinella` dice se è attiva.

## Limiti onesti

- **Contro root non c'è garanzia.** Una sentinella sulla stessa macchina non può resistere a chi diventa root:
  potrebbe spegnerla o falsare i log. Per questo c'è il **battito**. Consiglio anche una **trappola esterna**: un
  canary token (canarytokens.org) messo sul server come falso file di credenziali. Se qualcuno lo usa, ti arriva
  una mail da un servizio esterno, anche se il server è compromesso.
- **Gli accessi ad Alfred dall'app non sono ancora sorvegliati.** Il token Firebase dei telefoni cambia da solo, e
  avviserebbe a vuoto: va pensato a parte.
- **`sudo` da un utente «conosciuto» non avvisa più.** Un intruso entrato con una chiave nuova però fa scattare prima
  l'allarme dell'accesso SSH.

## Test

`tests/test_sentinel.py` verifica:
- le righe di SSH, sudo, su e auth.log;
- che le impronte siano uguali a quelle di `ssh-keygen`;
- i file critici, senza chiavi intere né segreti negli eventi;
- utenti, porte, il giro completo con la coda di consegna;
- l'avvio senza token e la sintassi di `install.sh`.

`tests/test_security.py` verifica:
- fotografia e primo battito;
- allarme, «Sono io» e poi silenzio;
- IP conosciuti, «Non sono io» con la lista;
- porte, file con segreti, tentativi contati, briefing;
- la sentinella che tace e torna;
- i container;
- i tool riservati agli amministratori;
- il routing e l'endpoint (404, 401, 400, 413, 200).
