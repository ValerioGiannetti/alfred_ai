# CI/CD del backend

Ogni modifica al backend viene provata da GitHub. Quando arriva su `main` diventa un'immagine Docker e il server
si aggiorna da solo. Se la nuova versione non parte, il server torna a quella di prima.

## Il flusso

```
pull request o push su main (qualunque cartella)
        │
        ▼
   test (pytest)  ──── rosso: si ferma qui
        │ verde, ed è main (o "Run workflow")
        ▼
   immagine  valeriogiannetti/alfred_backend:3.2.0-a1b2c3d  (+ :3.2.0 e :latest)
        │
        ▼
   deploy via SSH: deploy.sh 3.2.0-a1b2c3d
        ├─ ALFRED_TAG nel .env → pull delle sole immagini di Alfred → up -d
        ├─ il container usa la nuova immagine? /health risponde con la nuova versione?
        │      no → ALFRED_TAG di prima, up -d, errore (rosso su GitHub)
        ▼
   controllo dall'esterno: https://alfred-ai-be.duckdns.org/health
```

## I file

| File | Cosa fa |
|---|---|
| `.github/workflows/backend.yml` | i tre job: `test`, `image`, `deploy` |
| `alfred-backend/deploy/deploy.sh` | l'aggiornamento sul server, con controllo e ritorno indietro |
| `alfred-backend/VERSION` | la versione base (oggi `3.2.0`); la cambi tu quando vuoi un numero nuovo |
| `alfred-backend/Dockerfile` | `ARG ALFRED_VERSION`, passato dal CI/CD e scritto nell'ambiente |
| `rest_new.py` | `GET /health` restituisce anche `version` |
| `deploy/docker-compose.server.yml` | l'immagine è `valeriogiannetti/alfred_backend:${ALFRED_TAG:-latest}` |

### `backend.yml`

- **Quando parte**: su ogni pull request e dopo ogni merge (o push) su `main`, qualunque cartella sia cambiata;
  a mano con «Run workflow». Lo stesso vale per i workflow Android e Desktop Windows: a ogni merge partono
  tutti e tre (APK, backend con aggiornamento del server, installer Windows).
- **test**: Python 3.13, le librerie di sistema per il CAD e i font DejaVu, `pip install -r requirements.txt`
  (con la cache di pip), poi `pytest`.
- **image**: solo su `main` o a mano, e solo se ci sono i secrets di Docker Hub (senza, un avviso e niente
  errore).
  - Tag `VERSION-commit` (es. `3.2.0-a1b2c3d`): ogni immagine è riconoscibile e si può tornare a una qualsiasi.
  - Anche `:3.2.0` e `:latest`.
  - Cache dei layer su GitHub: se cambia solo il codice, le dipendenze non si reinstallano.
- **deploy**: ambiente `production`. Da Settings → Environments puoi chiedere un'approvazione manuale prima di
  ogni aggiornamento.
  - Prepara la chiave SSH: `known_hosts` dal secret oppure, se manca, da `ssh-keyscan` con un avviso.
  - Manda `deploy.sh` al server attraverso SSH (`bash -s`), senza bisogno di copiarlo prima.
- **concurrency**: su `main` un aggiornamento non viene mai interrotto da quello dopo, che aspetta il suo turno.
  Sugli altri branch un push nuovo annulla i test vecchi.

### `deploy.sh`

1. Controlla che il compose prenda la versione da `${ALFRED_TAG}`. Se c'è un numero fisso, si ferma e dice come
   cambiarlo.
2. Legge la versione attuale dal `.env`, per poterci tornare.
3. Trova i servizi che usano l'immagine di Alfred (`alfred` e `corpus` se c'è) leggendo `docker compose config`.
   Scarica solo quelli: Qdrant, Caddy e il proxy di Docker non vengono toccati.
4. Scrive il nuovo `ALFRED_TAG`, poi `docker compose pull` e `docker compose up -d` su quei servizi.
5. Verifica che `alfred_backend` usi davvero l'immagine nuova e che `/health`, chiamato dentro il container, dia
   `ok` e la versione giusta. Lo riprova per 200 secondi, il tempo che serve a caricare i modelli.
6. Se un passo fallisce: rimette la versione di prima, riavvia, mostra le ultime righe del log ed esce con
   errore.
7. Se tutto va bene, `docker image prune` toglie le immagini vecchie non usate.

Si può lanciare anche a mano sul server, per esempio per tornare a una versione precedente:
```
bash /opt/alfred_ai/deploy.sh 3.2.0-a1b2c3d
```
Per farlo copia il file sul server: `alfred-backend/deploy/deploy.sh`.

## Da fare una volta

### 1. Il compose sul server

In `/opt/alfred_ai/docker-compose.yml` la riga dell'immagine di Alfred (e di `corpus`, se c'è) deve essere:
```yaml
image: valeriogiannetti/alfred_backend:${ALFRED_TAG:-latest}
```
senza `build:`. Il riferimento è `deploy/docker-compose.server.yml`.

### 2. Un utente per il deploy (consigliato)

È meglio di root, perché la chiave può solo usare Docker e quella cartella:
```
adduser --disabled-password --gecos "" deploy
usermod -aG docker deploy
# SOLO la cartella e il .env, NON in modo ricorsivo: progetti/ e corpus/ devono restare dell'utente
# del container (uid 10001), altrimenti Alfred non riesce più a scriverci ("Permission denied")
chown deploy:deploy /opt/alfred_ai /opt/alfred_ai/.env /opt/alfred_ai/docker-compose.yml
chown -R 10001:10001 /opt/alfred_ai/progetti /opt/alfred_ai/corpus
su - deploy -c "docker login"                  # se il repository su Docker Hub è privato
```

### 3. La chiave SSH (sul tuo PC)

```
ssh-keygen -t ed25519 -f alfred_deploy -C "github-actions" -N ""
ssh-copy-id -i alfred_deploy.pub deploy@167.233.19.53
ssh-keyscan 167.233.19.53          # l'output va nel secret DEPLOY_KNOWN_HOSTS
```

### 4. I secrets su GitHub

Settings → Secrets and variables → Actions:

| Secret | Valore |
|---|---|
| `DOCKERHUB_USERNAME` | `valeriogiannetti` |
| `DOCKERHUB_TOKEN` | Docker Hub → Account settings → Personal access tokens (Read & Write) |
| `DEPLOY_HOST` | `167.233.19.53` |
| `DEPLOY_USER` | `deploy` (o `root`) |
| `DEPLOY_SSH_KEY` | il contenuto del file `alfred_deploy` (chiave privata) |
| `DEPLOY_KNOWN_HOSTS` | l'output di `ssh-keyscan` |

Variables facoltative: `DEPLOY_PATH` (predefinita `/opt/alfred_ai`), `DEPLOY_PORT` (22), `ALFRED_URL`.

Non mettere mai queste chiavi nel codice o in chat: stanno solo nei secrets di GitHub.

## Versioni

- Per un numero nuovo cambia `alfred-backend/VERSION` (es. `3.3.0`). Il commit si aggiunge da solo.
- Quale versione gira: `curl https://alfred-ai-be.duckdns.org/health`, campo `version`.
- Per tornare indietro: lancia di nuovo il workflow da un commit precedente, oppure usa `deploy.sh` a mano con
  il tag vecchio.
